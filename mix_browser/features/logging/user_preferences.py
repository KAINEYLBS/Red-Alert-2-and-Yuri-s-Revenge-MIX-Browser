from __future__ import annotations

from mix_browser.shared.application_logging import LOG_CATEGORIES
from mix_browser.shared.user_preferences import UserPreferenceDefinition


def create_logging_user_preferences(
    *,
    developer_mode: bool = False,
) -> tuple[UserPreferenceDefinition, ...]:  # @arch mix-browser.logging-preference-definitions utility | en: Defines logging preference defaults for normal and developer-mode launches | zh: 为普通启动和开发者模式定义日志首选项默认值
    application_logging_default = developer_mode
    category_defaults = {
        category.key: (
            category.key == "application"
            if developer_mode
            else category.enabled_by_default
        )
        for category in LOG_CATEGORIES
    }
    return (
        UserPreferenceDefinition(
            "logging/enabled",
            "Enable application logging",
            "Logging",
            "Log output",
            application_logging_default,
            "custom",
            bool,
        ),
        *(
            UserPreferenceDefinition(
                f"logging/categories/{category.key}",
                category.label,
                "Logging",
                "Log categories",
                category_defaults[category.key],
                "custom",
                bool,
            )
            for category in LOG_CATEGORIES
        ),
    )
