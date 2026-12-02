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

import time

from monitoring.metrics import DB_ERRORS, DB_QUERY_DURATION


class QueryMetricsWrapper:
    """
    A Django execute wrapper that times every query run through the ORM or a
    cursor, labelled by database alias ("default" or "tark").
    https://docs.djangoproject.com/en/stable/topics/db/instrumentation/
    """

    def __call__(self, execute, sql, params, many, context):
        alias = context["connection"].alias
        start = time.perf_counter()
        try:
            return execute(sql, params, many, context)
        except Exception as exc:
            DB_ERRORS.labels(alias, type(exc).__name__).inc()
            raise
        finally:
            DB_QUERY_DURATION.labels(alias).observe(time.perf_counter() - start)


query_metrics_wrapper = QueryMetricsWrapper()


def install_query_metrics(sender, connection, **kwargs):
    """
    connection_created handler. The same DatabaseWrapper object is reused when
    it reconnects, so only add the wrapper once to avoid counting queries twice.
    """
    if query_metrics_wrapper not in connection.execute_wrappers:
        connection.execute_wrappers.append(query_metrics_wrapper)
