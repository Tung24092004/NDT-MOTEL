"""Isolated R02 test database, named explicitly by the invoking process."""
import os

from motel_management.settings import *  # noqa: F403
from motel_management.settings import DATABASES as PROJECT_DATABASES

DATABASES = {alias: config.copy() for alias, config in PROJECT_DATABASES.items()}
DATABASES["default"]["TEST"] = {"NAME": os.environ["RESIDENT_R02_TEST_DB"]}
