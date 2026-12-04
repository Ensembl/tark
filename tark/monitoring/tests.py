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

from types import SimpleNamespace

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve
from prometheus_client import REGISTRY

from monitoring.db import install_query_metrics, query_metrics_wrapper
from monitoring.middleware import PrometheusMiddleware


def sample(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


class PrometheusMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def run_middleware(self, request, view):
        def get_response(req):
            req.resolver_match = resolve(req.path_info)
            return view(req)
        return PrometheusMiddleware(get_response)(request)

    def test_counts_request_by_view_name_and_status(self):
        labels = {'view': 'robots_file', 'method': 'GET', 'status': '200'}
        before = sample('tark_http_requests_total', **labels)
        hist_before = sample('tark_http_request_duration_seconds_count',
                             view='robots_file', method='GET')

        self.run_middleware(self.factory.get('/robots.txt'),
                            lambda req: HttpResponse('ok'))

        self.assertEqual(sample('tark_http_requests_total', **labels), before + 1)
        self.assertEqual(
            sample('tark_http_request_duration_seconds_count',
                   view='robots_file', method='GET'),
            hist_before + 1,
        )

    def test_unknown_method_is_collapsed(self):
        labels = {'view': 'robots_file', 'method': 'other', 'status': '405'}
        before = sample('tark_http_requests_total', **labels)

        self.run_middleware(self.factory.generic('BREW', '/robots.txt'),
                            lambda req: HttpResponse(status=405))

        self.assertEqual(sample('tark_http_requests_total', **labels), before + 1)

    def test_unresolved_and_static_paths(self):
        middleware = PrometheusMiddleware(lambda req: HttpResponse(status=404))
        before_static = sample('tark_http_requests_total',
                               view='static', method='GET', status='404')
        before_unresolved = sample('tark_http_requests_total',
                                   view='<unresolved>', method='GET', status='404')

        middleware(self.factory.get('/static/css/missing.css'))
        middleware(self.factory.get('/no/such/page'))

        self.assertEqual(sample('tark_http_requests_total',
                                view='static', method='GET', status='404'),
                         before_static + 1)
        self.assertEqual(sample('tark_http_requests_total',
                                view='<unresolved>', method='GET', status='404'),
                         before_unresolved + 1)

    def test_process_exception_counts_type(self):
        request = self.factory.get('/robots.txt')
        request.resolver_match = resolve('/robots.txt')
        labels = {'view': 'robots_file', 'type': 'ValueError'}
        before = sample('tark_http_exceptions_total', **labels)

        result = PrometheusMiddleware(lambda req: None).process_exception(
            request, ValueError('boom'))

        self.assertIsNone(result)
        self.assertEqual(sample('tark_http_exceptions_total', **labels), before + 1)


class QueryMetricsTests(SimpleTestCase):
    def test_every_configured_database_is_exported(self):
        from django.conf import settings
        for alias in settings.DATABASES:
            self.assertIsNotNone(
                REGISTRY.get_sample_value('tark_db_query_duration_seconds_count',
                                          {'alias': alias}),
                f'no series for database alias {alias!r}',
            )

    def test_wrapper_is_installed_once(self):
        connection = SimpleNamespace(execute_wrappers=[])
        install_query_metrics(sender=None, connection=connection)
        install_query_metrics(sender=None, connection=connection)
        self.assertEqual(connection.execute_wrappers, [query_metrics_wrapper])

    def test_wrapper_times_queries_and_counts_errors(self):
        context = {'connection': SimpleNamespace(alias='tark')}
        count_before = sample('tark_db_query_duration_seconds_count', alias='tark')
        errors_before = sample('tark_db_errors_total', alias='tark', type='RuntimeError')

        result = query_metrics_wrapper(lambda *a: 'rows', 'SELECT 1', None, False, context)

        def failing_execute(*args):
            raise RuntimeError('lost connection')

        with self.assertRaises(RuntimeError):
            query_metrics_wrapper(failing_execute, 'SELECT 1', None, False, context)

        self.assertEqual(result, 'rows')
        self.assertEqual(sample('tark_db_query_duration_seconds_count', alias='tark'),
                         count_before + 2)
        self.assertEqual(sample('tark_db_errors_total', alias='tark', type='RuntimeError'),
                         errors_before + 1)
