"""Verify Thundercloud timing is aligned with absolute action timestamps."""

import numpy as np

from fflogs_rotation.black_mage import BlackMageActions


def test_thundercloud_bands_use_report_start():
    """Convert report-relative aura bands using the response's start time."""
    mage = BlackMageActions.__new__(BlackMageActions)
    mage._thundercloud_times([{"bands": [{"startTime": 100, "endTime": 250}]}], 1000)
    np.testing.assert_array_equal(mage.thundercloud_times, [[1100, 1250]])


def test_absent_thundercloud_has_empty_sentinel():
    """Retain the sentinel for fights without a Thundercloud aura."""
    mage = BlackMageActions.__new__(BlackMageActions)
    mage._thundercloud_times([], 1000)
    np.testing.assert_array_equal(mage.thundercloud_times, [[0, 0]])
