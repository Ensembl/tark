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

from tark.settings import env
import os

SECRET_KEY = os.getenv('SECRET_KEY', "BACKUP_SECRET")


# Django's MySQL backend expects strings, including for unset connection options.
DATABASE_NAME = os.getenv('DATABASE_NAME', '')
DATABASE_PORT = os.getenv('DATABASE_PORT', '')
DATABASE_USER = os.getenv('DATABASE_USER', '')
DATABASE_PASSWORD = os.getenv('DATABASE_PASSWORD', '')
DATABASE_HOST = os.getenv('DATABASE_HOST', '')


def non_negative_int_env(name, default):
    """Read a whole number of seconds from the environment; 0 means "no limit"."""
    raw = os.getenv(name, default)
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number of seconds, got {raw!r}")
    if value < 0:
        raise ValueError(f"{name} must be 0 (no limit) or positive, got {value}")
    return value


# Longest a single read-only SELECT may run before MySQL cancels it
# (max_execution_time). 0 disables the limit.
DB_QUERY_TIMEOUT_SECONDS = non_negative_int_env('DB_QUERY_TIMEOUT_SECONDS', '60')

# Time budget for all of one request's database queries. 0 disables it.
REQUEST_DEADLINE_SECONDS = non_negative_int_env('REQUEST_DEADLINE_SECONDS', '120')

# Longest one call to the EBI alignment service (EMBOSS Needle, Clustal Omega)
# may wait for a reply. 0 disables the limit.
ALIGNMENT_SERVICE_TIMEOUT_SECONDS = non_negative_int_env('ALIGNMENT_SERVICE_TIMEOUT_SECONDS', '60')

# Longest the LRG ID lookup (EBI Search) on the transcript details page may
# wait for a reply. 0 disables the limit.
LRG_LOOKUP_TIMEOUT_SECONDS = non_negative_int_env('LRG_LOOKUP_TIMEOUT_SECONDS', '5')

debug_value = os.getenv('DEBUG', "0")
DEBUG = True if debug_value == "1" else False
ALLOWED_HOSTS = os.getenv('DJANGO_ALLOWED_HOSTS', "").split(" ")
