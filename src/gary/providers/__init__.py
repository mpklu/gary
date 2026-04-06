"""LLM provider registry for Gary.

Usage::

    from gary.providers import register, get_provider, get_local_providers, get_all_provider_names
    from gary.providers.base import BaseLLMProvider

    # Register a provider class under an explicit name
    register("myprovider", MyProvider)

    # Retrieve an instantiated provider by name (kwargs forwarded to constructor)
    provider = get_provider("myprovider", base_url="http://localhost:11434")

    # List local-only providers (returns classes)
    local = get_local_providers()

    # List all registered names
    names = get_all_provider_names()
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gary.providers.base import BaseLLMProvider

# Registry: maps provider name -> provider class
PROVIDERS: dict[str, type[BaseLLMProvider]] = {}


def register(name: str, cls: type[BaseLLMProvider]) -> None:
    """Register a provider class in the global registry under an explicit name.

    Args:
        name: The name to register the provider under (e.g. "ollama", "gemini").
        cls: A concrete subclass of BaseLLMProvider.
    """
    PROVIDERS[name] = cls


def get_provider(name: str, **kwargs: Any) -> BaseLLMProvider:
    """Return an instantiated provider by name.

    Args:
        name: The provider's name string (e.g. "ollama", "gemini").
        **kwargs: Keyword arguments forwarded to the provider's constructor.

    Returns:
        An instance of the registered provider class.

    Raises:
        KeyError: If no provider with that name is registered.
    """
    if name not in PROVIDERS:
        raise KeyError(f"Unknown LLM provider: {name!r}. Registered: {list(PROVIDERS)}")
    return PROVIDERS[name](**kwargs)


def get_local_providers() -> list[type[BaseLLMProvider]]:
    """Return all registered provider classes that run locally (is_local=True).

    Returns:
        List of local provider classes (may be empty).
    """
    return [cls for cls in PROVIDERS.values() if cls.is_local]


def get_all_provider_names() -> list[str]:
    """Return the names of all registered providers.

    Returns:
        List of provider name strings.
    """
    return list(PROVIDERS.keys())
