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

import importlib.util
import os
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

# gunicorn.conf.py sits at the repository root, next to the tark/ project directory.
GUNICORN_CONF = Path(__file__).resolve().parents[3] / "gunicorn.conf.py"


def load_gunicorn_conf(**environ):
    with mock.patch.dict(os.environ, environ):
        os.environ.pop("PROMETHEUS_MULTIPROC_DIR", None)
        spec = importlib.util.spec_from_file_location("gunicorn_conf_under_test", GUNICORN_CONF)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


# ./manage.py test tark.tests.test_gunicorn_config --settings=tark.settings.test
class GunicornTimeoutTest(SimpleTestCase):

    def test_default_worker_timeout(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("GUNICORN_TIMEOUT_SECONDS", None)
            self.assertEqual(load_gunicorn_conf().timeout, 300)

    def test_worker_timeout_from_environment(self):
        self.assertEqual(load_gunicorn_conf(GUNICORN_TIMEOUT_SECONDS="150").timeout, 150)
        self.assertEqual(load_gunicorn_conf(GUNICORN_TIMEOUT_SECONDS="0").timeout, 0)

    def test_rejects_bad_values(self):
        for bad in ("-1", "5m", ""):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                load_gunicorn_conf(GUNICORN_TIMEOUT_SECONDS=bad)
