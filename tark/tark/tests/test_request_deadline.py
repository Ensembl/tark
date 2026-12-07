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
"""

from unittest import mock

from django.conf import settings
from django.db import OperationalError, connections
from django.http import JsonResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import path

from tark import request_deadline
from tark.request_deadline import (ER_QUERY_TIMEOUT, DeadlineQueryWrapper, RequestDeadlineExceeded,
                                   add_max_execution_time_hint)
from tark.tests.test_db_query_timeout import SLOW_SELECT
from tark_web.utils.apiutils import ApiUtils


def run_wrapper(wrapper, sql):
    """Call the wrapper with a fake execute and return the SQL that reached it."""
    seen = []
    wrapper(lambda sql, params, many, context: seen.append(sql), sql, None, False, {})
    return seen[0]


class DeadlineQueryWrapperTest(SimpleTestCase):

    def wrapper(self, remaining_seconds, query_timeout_seconds=60):
        return DeadlineQueryWrapper(1000.0 + remaining_seconds, query_timeout_seconds)

    @mock.patch.object(request_deadline.time, "monotonic", return_value=1000.0)
    def test_plenty_of_time_leaves_sql_alone(self, _):
        self.assertEqual(run_wrapper(self.wrapper(119), "SELECT 1"), "SELECT 1")

    @mock.patch.object(request_deadline.time, "monotonic", return_value=1000.0)
    def test_near_deadline_select_gets_remaining_time_hint(self, _):
        sql = run_wrapper(self.wrapper(12.5), "  select distinct a FROM t")
        self.assertEqual(sql, "SELECT /*+ MAX_EXECUTION_TIME(12500) */ distinct a FROM t")

    @mock.patch.object(request_deadline.time, "monotonic", return_value=1000.0)
    def test_hint_always_added_when_per_query_limit_disabled(self, _):
        sql = run_wrapper(self.wrapper(119, query_timeout_seconds=0), "SELECT 1")
        self.assertEqual(sql, "SELECT /*+ MAX_EXECUTION_TIME(119000) */ 1")

    @mock.patch.object(request_deadline.time, "monotonic", return_value=1000.0)
    def test_deadline_passed_raises_without_running_query(self, _):
        execute = mock.Mock()
        with self.assertRaises(RequestDeadlineExceeded):
            self.wrapper(0)(execute, "SELECT 1", None, False, {})
        execute.assert_not_called()

    @mock.patch.object(request_deadline.time, "monotonic", return_value=1000.0)
    def test_mysql_cancellation_raised_as_deadline_exceeded(self, _):
        cancelled = OperationalError(ER_QUERY_TIMEOUT, "Query execution was interrupted")
        execute = mock.Mock(side_effect=cancelled)
        cases = [(10, "MySQL stopped a query at the request deadline"),   # hint added
                 (119, "MySQL stopped a query at the per-query limit")]  # session limit applies
        for remaining_seconds, message in cases:
            with self.subTest(remaining_seconds=remaining_seconds):
                with self.assertRaises(RequestDeadlineExceeded) as ctx:
                    self.wrapper(remaining_seconds)(execute, "SELECT 1", None, False, {})
                self.assertEqual(str(ctx.exception), message)
                self.assertIs(ctx.exception.__cause__, cancelled)

    @mock.patch.object(request_deadline.time, "monotonic", return_value=1000.0)
    def test_other_database_errors_pass_through(self, _):
        lost = OperationalError(2013, "Lost connection to MySQL server during query")
        with self.assertRaises(OperationalError) as ctx:
            self.wrapper(10)(mock.Mock(side_effect=lost), "SELECT 1", None, False, {})
        self.assertIs(ctx.exception, lost)

    def test_hint_only_added_to_selects(self):
        for sql in ("SET SESSION x=1", "UPDATE t SET a=1", "WITH c AS (SELECT 1) SELECT * FROM c", "SELECTED"):
            self.assertEqual(add_max_execution_time_hint(sql, 500), sql)


class RequestDeadlineMiddlewareCleanupTest(SimpleTestCase):
    """
    The deadline wrapper must be removed when the request ends, even when
    another wrapper was added during the request. The monitoring app adds its
    query-timing wrapper from connection_created, which fires mid-request
    because connections are opened on the first query. Django's
    execute_wrapper() context manager pops the *last* wrapper, which removed
    the timing wrapper and left a stale deadline wrapper behind; once it
    expired, every later query on that thread failed straight away.
    """

    def test_deadline_wrapper_removed_when_another_is_added_mid_request(self):
        def added_mid_request(execute, sql, params, many, context):
            return execute(sql, params, many, context)

        def view(request):
            for alias in connections:
                connections[alias].execute_wrappers.append(added_mid_request)
            return JsonResponse({})

        before = {alias: list(connections[alias].execute_wrappers) for alias in connections}
        try:
            request_deadline.RequestDeadlineMiddleware(view)(RequestFactory().get("/"))
            for alias in connections:
                self.assertEqual(connections[alias].execute_wrappers, before[alias] + [added_mid_request], alias)
        finally:
            for alias in connections:
                connections[alias].execute_wrappers[:] = before[alias]

    def test_no_wrapper_left_behind_when_the_view_raises(self):
        def view(request):
            raise RuntimeError("boom")

        before = {alias: list(connections[alias].execute_wrappers) for alias in connections}
        with self.assertRaises(RuntimeError):
            request_deadline.RequestDeadlineMiddleware(view)(RequestFactory().get("/"))
        for alias in connections:
            self.assertEqual(connections[alias].execute_wrappers, before[alias], alias)


# A deliberately slow page used to test the middleware.
def query_view(request):
    with connections["tark"].cursor() as cursor:
        cursor.execute("SELECT 1")
        return JsonResponse({"result": cursor.fetchone()[0]})


def slow_view(request):
    with connections["tark"].cursor() as cursor:
        limit_ms = request.GET.get("query_limit_ms")
        if limit_ms:
            cursor.execute("SET SESSION max_execution_time=%s", [int(limit_ms)])
        try:
            cursor.execute(SLOW_SELECT)
        finally:
            if limit_ms:
                cursor.execute("SET SESSION max_execution_time=%s", [settings.DB_QUERY_TIMEOUT_SECONDS * 1000])
    return JsonResponse({})


def page_view(request):
    return JsonResponse({"api_status": ApiUtils.internal_get(request, "/slow/").status_code})


urlpatterns = [path("query/", query_view), path("slow/", slow_view), path("page/", page_view)]


# ./manage.py test tark.tests.test_request_deadline --settings=tark.settings.test
@override_settings(ROOT_URLCONF=__name__)
class RequestDeadlineMiddlewareTest(TestCase):
    databases = {"default", "tark"}

    def test_queries_run_within_the_deadline(self):
        response = self.client.get("/query/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"result": 1})

    @override_settings(REQUEST_DEADLINE_SECONDS=120)
    def test_query_after_deadline_returns_503(self):
        # The request starts at t=0; the view's query runs at t=121.
        with mock.patch.object(request_deadline.time, "monotonic", side_effect=[0.0, 121.0]), \
                self.assertLogs("tark", level="ERROR") as logs:
            response = self.client.get("/query/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.content.decode(), request_deadline.DEADLINE_MESSAGE)
        self.assertEqual(logs.output, [
            "ERROR:tark:Request took too long (request deadline passed before running a query): /query/"])

    @override_settings(REQUEST_DEADLINE_SECONDS=0)
    def test_zero_disables_the_deadline(self):
        with mock.patch.object(request_deadline.time, "monotonic", side_effect=AssertionError("not used")):
            response = self.client.get("/query/")
        self.assertEqual(response.status_code, 200)

    def test_mysql_cancels_a_select_at_the_deadline(self):
        # 0.3s left of the request budget: the hint makes MySQL stop the query.
        wrapper = DeadlineQueryWrapper(request_deadline.time.monotonic() + 0.3, 60)
        with connections["tark"].execute_wrapper(wrapper), connections["tark"].cursor() as cursor:
            with self.assertRaises(RequestDeadlineExceeded) as ctx:
                cursor.execute(SLOW_SELECT)
        self.assertEqual(str(ctx.exception), "MySQL stopped a query at the request deadline")
        self.assertIsInstance(ctx.exception.__cause__, OperationalError)
        self.assertEqual(ctx.exception.__cause__.args[0], ER_QUERY_TIMEOUT)

    # The two cases below run a real slow SELECT that MySQL stops part-way.

    @override_settings(REQUEST_DEADLINE_SECONDS=1)
    def test_query_running_at_the_deadline_returns_503(self):
        with self.assertLogs("tark", level="ERROR") as logs:
            response = self.client.get("/slow/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.content.decode(), request_deadline.DEADLINE_MESSAGE)
        self.assertEqual(logs.output, [
            "ERROR:tark:Request took too long (MySQL stopped a query at the request deadline): /slow/"])

    @override_settings(REQUEST_DEADLINE_SECONDS=120)
    def test_query_over_the_per_query_limit_returns_503(self):
        with self.assertLogs("tark", level="ERROR") as logs:
            response = self.client.get("/slow/", {"query_limit_ms": 200})

        self.assertEqual(response.status_code, 503)
        self.assertEqual(logs.output, [
            "ERROR:tark:Request took too long (MySQL stopped a query at the per-query limit): /slow/"])

    @override_settings(REQUEST_DEADLINE_SECONDS=1)
    def test_internal_api_call_stopped_at_the_deadline_returns_503(self):
        # A web page calling the API in-process: the inner view's query is
        # stopped and the page sees a 503, not a 500.
        with self.assertLogs("tark", level="ERROR") as logs:
            response = self.client.get("/page/")

        self.assertEqual(response.json(), {"api_status": 503})
        self.assertEqual(logs.output, [
            "ERROR:tark:Internal API call took too long (MySQL stopped a query at the request deadline): /slow/"])


@override_settings(ROOT_URLCONF=__name__, REQUEST_DEADLINE_SECONDS=120)
class RequestDeadlineAcrossRequestsTest(TransactionTestCase):
    """
    The real-world failure: Django opens a new connection in every request
    (CONN_MAX_AGE=0), the monitoring app adds its wrapper when it does, and a
    stale deadline wrapper from an earlier request then failed every query
    once that earlier request's deadline had passed.
    """
    databases = {"default", "tark"}

    def test_later_request_is_not_cut_off_by_an_earlier_deadline(self):
        # Start like a fresh worker thread: no wrappers yet, so the monitoring
        # app adds its wrapper when the first query opens the connection.
        saved = {alias: list(connections[alias].execute_wrappers) for alias in connections}
        for alias in connections:
            connections[alias].execute_wrappers.clear()

        clock = {"now": 0.0}
        try:
            with mock.patch.object(request_deadline.time, "monotonic", side_effect=lambda: clock["now"]):
                for start in (0.0, 200.0):  # the second request starts after the first one's deadline
                    for alias in connections:
                        connections[alias].close()  # so the query below opens it mid-request
                    clock["now"] = start
                    response = self.client.get("/query/")
                    self.assertEqual(response.status_code, 200, "request starting at t=%s" % start)
            for alias in connections:
                self.assertFalse(any(isinstance(w, DeadlineQueryWrapper)
                                     for w in connections[alias].execute_wrappers), alias)
        finally:
            for alias in connections:
                connections[alias].execute_wrappers[:] = saved[alias]
