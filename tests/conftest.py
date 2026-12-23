import copy

import pytest
from builders import SPEC_VALUES

from tradeguide.settings import settings_from_dict


@pytest.fixture
def settings():
    return settings_from_dict(copy.deepcopy(SPEC_VALUES))
