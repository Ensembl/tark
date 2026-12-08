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
from django.test import SimpleTestCase, TestCase

from tark.request_deadline import ER_QUERY_TIMEOUT
from tark.settings.secrets import non_negative_int_env

# A SELECT that takes far longer than any limit used here.
SLOW_SELECT = ("SELECT COUNT(*) FROM information_schema.COLLATIONS a, information_schema.COLLATIONS b, "
               "information_schema.COLLATIONS c, information_schema.COLLATIONS d")



# ./manage.py test tark.tests.test_db_query_timeout --settings=tark.settings.test
class DbQueryTimeoutTest(TestCase):
    databases = {"default", "tark"}

    def test_every_connection_has_the_configured_limit(self):
        for alias in ("default", "tark"):
            with connections[alias].cursor() as cursor:
                cursor.execute("SELECT @@SESSION.max_execution_time")
                self.assertEqual(cursor.fetchone()[0], settings.DB_QUERY_TIMEOUT_SECONDS * 1000, alias)

    def test_default_keeps_strict_sql_mode(self):
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT @@SESSION.sql_mode")
            self.assertIn("STRICT_TRANS_TABLES", cursor.fetchone()[0])

    def test_mysql_cancels_a_select_over_the_limit(self):
        with connections["tark"].cursor() as cursor:
            cursor.execute("SET SESSION max_execution_time=200")
            try:
                with self.assertRaises(OperationalError) as ctx:
                    cursor.execute(SLOW_SELECT)
                self.assertEqual(ctx.exception.args[0], ER_QUERY_TIMEOUT)
            finally:
                cursor.execute("SET SESSION max_execution_time=%s", [settings.DB_QUERY_TIMEOUT_SECONDS * 1000])


class NonNegativeIntEnvTest(SimpleTestCase):

    def test_default_used_when_unset(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(non_negative_int_env("DB_QUERY_TIMEOUT_SECONDS", "60"), 60)

    def test_reads_value_and_allows_zero(self):
        with mock.patch.dict("os.environ", {"DB_QUERY_TIMEOUT_SECONDS": "0"}):
            self.assertEqual(non_negative_int_env("DB_QUERY_TIMEOUT_SECONDS", "60"), 0)

    def test_rejects_bad_values(self):
        for bad in ("-1", "1.5", "sixty"):
            with mock.patch.dict("os.environ", {"DB_QUERY_TIMEOUT_SECONDS": bad}):
                with self.assertRaises(ValueError):
                    non_negative_int_env("DB_QUERY_TIMEOUT_SECONDS", "60")
