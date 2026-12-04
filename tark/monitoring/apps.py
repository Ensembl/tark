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

from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    name = 'monitoring'
    verbose_name = 'Prometheus monitoring'

    def ready(self):
        from django.conf import settings
        from django.db.backends.signals import connection_created

        from monitoring.db import install_query_metrics
        from monitoring.metrics import DB_QUERY_DURATION

        connection_created.connect(
            install_query_metrics,
            dispatch_uid='monitoring.install_query_metrics',
        )

        # Export a zero series for every configured database. Otherwise a
        # database that is rarely queried (e.g. "default", which the router
        # only uses for Django's auth/session tables) has no series at all
        # and silently disappears from the dashboard.
        for alias in settings.DATABASES:
            DB_QUERY_DURATION.labels(alias)
