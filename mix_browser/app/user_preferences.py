from __future__ import annotations

from mix_browser.features.browser.user_preferences import (
    BROWSER_USER_PREFERENCES,
)
from mix_browser.features.logging.user_preferences import (
    create_logging_user_preferences,
)
from mix_browser.features.system_integration.user_preferences import (
    SYSTEM_INTEGRATION_USER_PREFERENCES,
)
from mix_browser.shared.user_preferences import (
    UserPreferenceRegistry,
)


# @arch mix-browser.application-preferences service | en: Composes preference definitions contributed by application feature owners | zh: 汇总应用功能模块提供的首选项定义
def create_application_preference_registry(
    *,
    developer_mode: bool = False,
) -> UserPreferenceRegistry:
    registry = UserPreferenceRegistry()
    registry.register_many(BROWSER_USER_PREFERENCES)
    registry.register_many(SYSTEM_INTEGRATION_USER_PREFERENCES)
    registry.register_many(
        create_logging_user_preferences(developer_mode=developer_mode)
    )
    return registry
