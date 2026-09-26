"""Which providers we can actually reach, and what to tell the user if not.

Kept out of the adapter because it's read on every page render (the Model
dropdown, the "no key" warning) and must not pull crewai's import tree in to
answer. The one place it does consult crewai is behind a try/except.
"""
import os

# Providers whose SDK accepts more than one env var name. crewai's Gemini
# client checks GOOGLE_API_KEY first, then GEMINI_API_KEY
# (crewai/llms/providers/gemini/completion.py), so either is valid and the
# precheck must not reject someone who set the other one.
PROVIDER_ENV_ALIASES = {
    'gemini': ('GEMINI_API_KEY', 'GOOGLE_API_KEY'),
}

# Fallback for providers crewai's own table doesn't name.
FALLBACK_ENV_VARS = {
    'openai':    'OPENAI_API_KEY',
    'anthropic': 'ANTHROPIC_API_KEY',
    'gemini':    'GEMINI_API_KEY',
    'groq':      'GROQ_API_KEY',
    'mistral':   'MISTRAL_API_KEY',
    'cohere':    'COHERE_API_KEY',
}


def provider_of(llm_model: str) -> str:
    """A bare model name (no "provider/" prefix) means OpenAI."""
    return llm_model.split('/', 1)[0].lower() if '/' in llm_model else 'openai'


def accepted_env_vars(llm_model: str) -> tuple:
    """Every env var that would satisfy this model, most-conventional first.

    Sourced from crewai's own ENV_VARS table so it stays correct as they add
    providers, with our alias table layered on for SDKs that accept several
    names.
    """
    provider = provider_of(llm_model)
    if provider in PROVIDER_ENV_ALIASES:
        return PROVIDER_ENV_ALIASES[provider]

    try:
        from crewai.constants import ENV_VARS
        names = tuple(
            entry['key_name'] for entry in ENV_VARS.get(provider, [])
            if entry.get('key_name')
        )
        if names:
            return names
    except Exception:
        pass

    return (FALLBACK_ENV_VARS.get(provider, f'{provider.upper()}_API_KEY'),)


def required_env_var(llm_model: str) -> str:
    """The name to show a user who hasn't configured this provider yet."""
    return accepted_env_vars(llm_model)[0]


def missing_credential(llm_model: str):
    """The env var to set when none of the accepted ones are present, else
    None — so a caller can fail with a clear message instead of a provider SDK
    stack trace. Providers needing no key (ollama) count as configured.

    Note this cannot tell you the model still *exists*: a valid key against a
    retired model id fails at request time, not here.
    """
    accepted = accepted_env_vars(llm_model)
    if any(os.environ.get(name) for name in accepted):
        return None
    if provider_of(llm_model) == 'ollama':   # local, no credential
        return None
    return accepted[0]


def available_models(current=None, choices=None):
    """The Model dropdown's options, each flagged with whether its provider
    actually has a credential — so the UI can say "no key" up front instead
    of only failing at send time.

    `choices` is the deployment's configured (value, label) list — passed in
    by the caller so this module never reads Django settings itself.
    `current` is always included even when it isn't among them, so an
    agent's stored value can never silently change under it.
    """
    choices = list(choices or [])
    if current and current not in [value for value, _ in choices]:
        choices.insert(0, (current, current))

    return [
        {
            'value': value,
            'label': label,
            'configured': missing_credential(value) is None,
            'env_var': required_env_var(value),
        }
        for value, label in choices
    ]
