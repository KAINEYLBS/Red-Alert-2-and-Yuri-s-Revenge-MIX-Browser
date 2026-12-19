from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QSettings


@dataclass(frozen=True, slots=True)
class PreferenceChoice:  # @arch mix-browser.user-preference-choice model | en: Defines one selectable value for a user preference | zh: 定义用户首选项中的一个可选值
    label: str
    value: object


@dataclass(frozen=True, slots=True)
class UserPreferenceDefinition:  # @arch mix-browser.user-preference-definition model | en: Describes a user preference's storage, editor, context, and reset behavior | zh: 描述用户首选项的存储、编辑器、语境和重置行为
    key: str
    label: str
    page: str
    group: str
    default: object
    editor: str = "custom"
    value_type: type | None = None
    choices: tuple[PreferenceChoice, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    scope: str = "application"
    reset_group: str | None = None
    description: str | None = None
    tooltip: str | None = None


# @arch mix-browser.user-preference-registry component | en: Owns stable application preference definitions | zh: 管理稳定的应用首选项定义
class UserPreferenceRegistry:
    def __init__(self) -> None:
        self._definitions: dict[str, UserPreferenceDefinition] = {}

    def register(self, definition: UserPreferenceDefinition) -> None:
        if not definition.key.strip():
            raise ValueError("A user preference must have a non-empty key.")
        if not definition.label.strip() or not definition.page.strip() or not definition.group.strip():
            raise ValueError(
                f"User preference {definition.key!r} needs a label, page, and group."
            )
        if definition.reset_group is not None and not definition.reset_group.strip():
            raise ValueError(
                f"User preference {definition.key!r} has an empty reset group."
            )
        if definition.editor not in {
            "custom",
            "boolean",
            "choice",
            "integer",
            "color",
            "text",
            "directory",
        }:
            raise ValueError(
                f"User preference {definition.key!r} has unsupported editor "
                f"{definition.editor!r}."
            )
        expected_type = {
            "boolean": bool,
            "choice": type(definition.default),
            "integer": int,
            "color": str,
            "text": str,
            "directory": str,
        }.get(definition.editor)
        if expected_type is not None and (
            definition.value_type is not expected_type
            or type(definition.default) is not expected_type
        ):
            raise ValueError(
                f"User preference {definition.key!r} needs a {expected_type.__name__} "
                "default and matching value type for its editor."
            )
        if definition.editor == "choice" and not definition.choices:
            raise ValueError(
                f"Choice preference {definition.key!r} needs at least one option."
            )
        if definition.editor == "choice" and not any(
            choice.value == definition.default for choice in definition.choices
        ):
            raise ValueError(
                f"Choice preference {definition.key!r} must default to one of its options."
            )
        if definition.editor == "integer" and (
            definition.minimum is None
            or definition.maximum is None
            or definition.minimum > definition.maximum
        ):
            raise ValueError(
                f"Integer preference {definition.key!r} needs a valid range."
            )
        if definition.editor == "integer" and not (
            definition.minimum <= definition.default <= definition.maximum
        ):
            raise ValueError(
                f"Integer preference {definition.key!r} has a default outside its range."
            )
        if (
            definition.value_type is not None
            and not isinstance(definition.default, definition.value_type)
        ):
            raise ValueError(
                f"User preference {definition.key!r} has a default that does "
                "not match its value type."
            )
        if definition.key in self._definitions:
            raise ValueError(
                f"User preference {definition.key!r} is already registered."
            )
        for registered in self._definitions.values():
            if registered.page != definition.page:
                continue
            if registered.group == definition.group and (
                registered.reset_group != definition.reset_group
            ):
                raise ValueError(
                    f"Preferences in {definition.page!r}/{definition.group!r} "
                    "must share one reset group."
                )
            if (
                definition.reset_group is not None
                and registered.reset_group == definition.reset_group
                and registered.group != definition.group
            ):
                raise ValueError(
                    f"Reset group {definition.reset_group!r} must belong to one "
                    "preference group."
                )
        self._definitions[definition.key] = definition

    def register_many(
        self,
        definitions: tuple[UserPreferenceDefinition, ...],
    ) -> None:
        for definition in definitions:
            self.register(definition)

    def get(self, key: str) -> UserPreferenceDefinition | None:
        return self._definitions.get(key)

    def definitions(self) -> tuple[UserPreferenceDefinition, ...]:
        return tuple(self._definitions.values())

    def definitions_for_page(
        self,
        page: str,
        *,
        generated_only: bool = False,
    ) -> tuple[UserPreferenceDefinition, ...]:
        return tuple(
            definition
            for definition in self._definitions.values()
            if definition.page == page
            and (not generated_only or definition.editor != "custom")
        )

    def write(
        self,
        settings: QSettings,
        key: str,
        value: Any,
    ) -> None:
        settings.setValue(key, value)


# @arch mix-browser.preference-settings adapter | en: Routes preference and application-state writes to QSettings | zh: 将首选项与应用状态写入 QSettings
class UserPreferenceSettings:
    def __init__(
        self,
        settings: QSettings,
        registry: UserPreferenceRegistry,
    ) -> None:
        self._settings = settings
        self._registry = registry

    def set_preference(self, key: str, value: Any) -> None:
        self._registry.write(self._settings, key, value)

    def set_state(self, key: str, value: Any) -> None:
        """Persist non-preference application state without registering it."""
        self._settings.setValue(key, value)

    @property
    def registry(self) -> UserPreferenceRegistry:
        return self._registry

    def __getattr__(self, name: str) -> Any:
        return getattr(self._settings, name)
