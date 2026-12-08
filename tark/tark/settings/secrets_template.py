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

# Make this unique, and don't share it with anybody.
SECRET_KEY = 'xyz'

DEBUG = True
DATABASE_HOST = ''
DATABASE_NAME = ''
DATABASE_PORT = ''
DATABASE_USER = ''
DATABASE_PASSWORD = ''
ALLOWED_HOSTS = ['localhost', '127.0.0.1']

# Longest a single read-only SELECT may run before MySQL cancels it, in
# seconds. 0 disables the limit.
DB_QUERY_TIMEOUT_SECONDS = 60

# Time budget for all of one request's database queries, in seconds (see
# tark/request_deadline.py). 0 disables it.
REQUEST_DEADLINE_SECONDS = 120

# Longest one call to the EBI alignment service (EMBOSS Needle, Clustal Omega)
# may wait for a reply, in seconds. 0 disables the limit.
ALIGNMENT_SERVICE_TIMEOUT_SECONDS = 60

# Longest the LRG ID lookup (EBI Search) on the transcript details page may
# wait for a reply, in seconds. 0 disables the limit.
LRG_LOOKUP_TIMEOUT_SECONDS = 5
