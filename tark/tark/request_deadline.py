"""
.. See the NOTICE file distributed with this work for additional information
   regarding copyright ownership.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

A time budget for each request's database work.

Without this, a slow request keeps running its queries (and holds a gunicorn
worker) long after the ingress has given up on it, until gunicorn's --timeout
kills the whole worker. Every request gets REQUEST_DEADLINE_SECONDS to finish
its queries, and then a 503 response instead:

* before each query, if the budget is spent, RequestDeadlineExceeded is raised
  instead of running it;
* in the last DB_QUERY_TIMEOUT_SECONDS of the budget, each SELECT carries a
  MAX_EXECUTION_TIME hint for the time left, so MySQL cancels it at the
  deadline rather than up to a whole per-query limit later;
* when MySQL cancels a SELECT (at the deadline, or at the per-query limit),
  its error is raised as RequestDeadlineExceeded too, so the request gets the
  same 503 "took too long" response either way.

Work that runs no queries (pure Python) is not interrupted.
"""

import logging
import re
import time

from django.conf import settings
from django.db import OperationalError, connections
from django.http import HttpResponse

logger = logging.getLogger("tark")

DEADLINE_MESSAGE = "The request took too long to complete. Please try again later."

# MySQL's error when it stops a SELECT at max_execution_time or the hint.
ER_QUERY_TIMEOUT = 3024

# Optimizer hints are only allowed straight after the statement's first keyword.
LEADING_SELECT = re.compile(r"^\s*SELECT\b", re.IGNORECASE)


class RequestDeadlineExceeded(Exception):
    """
    The request ran out of time for its database work: its
    REQUEST_DEADLINE_SECONDS budget was spent, or MySQL stopped one of its
    SELECTs at the deadline or at DB_QUERY_TIMEOUT_SECONDS.
    """


class DeadlineQueryWrapper(object):
    """
    A Django execute wrapper enforcing one request's deadline.
    https://docs.djangoproject.com/en/stable/topics/db/instrumentation/
    """

    def __init__(self, deadline, query_timeout_seconds):
        self.deadline = deadline  # time.monotonic() value
        self.query_timeout_ms = query_timeout_seconds * 1000

    def __call__(self, execute, sql, params, many, context):
        remaining_ms = int((self.deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            raise RequestDeadlineExceeded("request deadline passed before running a query")

        # Only tighten MySQL's per-query limit when the deadline is the nearer
        # of the two; otherwise the session's max_execution_time applies.
        deadline_is_nearer = self.query_timeout_ms == 0 or remaining_ms < self.query_timeout_ms
        if deadline_is_nearer:
            sql = add_max_execution_time_hint(sql, remaining_ms)
        try:
            return execute(sql, params, many, context)
        except OperationalError as error:
            if error.args and error.args[0] == ER_QUERY_TIMEOUT:
                limit = "the request deadline" if deadline_is_nearer else "the per-query limit"
                raise RequestDeadlineExceeded("MySQL stopped a query at " + limit) from error
            raise


def add_max_execution_time_hint(sql, milliseconds):
    """Add a MAX_EXECUTION_TIME hint to a SELECT; leave other statements alone."""
    if not isinstance(sql, str) or not LEADING_SELECT.match(sql):
        return sql
    return LEADING_SELECT.sub("SELECT /*+ MAX_EXECUTION_TIME({}) */".format(milliseconds), sql, count=1)


def remove_by_identity(items, item):
    """Remove `item` itself from the list (not just an equal object), if present."""
    for index in range(len(items) - 1, -1, -1):
        if items[index] is item:
            del items[index]
            return


class RequestDeadlineMiddleware(object):

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        seconds = settings.REQUEST_DEADLINE_SECONDS
        if not seconds:
            return self.get_response(request)

        wrapper = DeadlineQueryWrapper(time.monotonic() + seconds, settings.DB_QUERY_TIMEOUT_SECONDS)
        # Connections are per thread, so this only affects this request.
        # Not connection.execute_wrapper(): that pops the *last* wrapper on
        # exit, and the monitoring app appends its own wrapper mid-request
        # (from connection_created), so ours would be left behind and fail
        # every later query on this thread once its deadline passed.
        wrapped = [connections[alias] for alias in connections]
        for connection in wrapped:
            connection.execute_wrappers.append(wrapper)
        try:
            return self.get_response(request)
        finally:
            for connection in wrapped:
                remove_by_identity(connection.execute_wrappers, wrapper)

    def process_exception(self, request, exception):
        if isinstance(exception, RequestDeadlineExceeded):
            logger.error("Request took too long (%s): %s", exception, request.path)
            return HttpResponse(DEADLINE_MESSAGE, status=503, content_type="text/plain")
        return None
