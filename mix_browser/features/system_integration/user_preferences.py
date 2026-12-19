from __future__ import annotations

from mix_browser.features.system_integration.settings import (
    SHOW_BASIC_OPERATION_DIALOG_ONLY_ON_ISSUES_KEY,
)
from mix_browser.shared.user_preferences import UserPreferenceDefinition


SYSTEM_INTEGRATION_USER_PREFERENCES = (
    UserPreferenceDefinition(
        SHOW_BASIC_OPERATION_DIALOG_ONLY_ON_ISSUES_KEY,
        "Only show operation dialogs for conflicts or errors",
        "System Integration",
        "Basic file operations",
        False,
        "custom",
        bool,
    ),
)
