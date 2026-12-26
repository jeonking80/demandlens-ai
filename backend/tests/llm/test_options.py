from app.config import Settings
from app.llm.options import llm_options


def settings(key):
    return Settings(local_llm_router_url="http://r:1/", local_llm_coder_url="http://c:2", gemini_api_key=key)


def test_gemini_is_offered_only_with_a_key():
    assert list(llm_options(settings(""))) == ["local_router", "local_coder"]
    assert list(llm_options(settings("k"))) == ["local_router", "local_coder", "gemini"]


def test_addresses_and_limits():
    options = llm_options(settings("k"))
    assert (options["local_router"].base_url, options["local_coder"].base_url) == ("http://r:1/v1", "http://c:2/v1")
    assert [option.timeout_s for option in options.values()] == [180, 60, 60]
    assert [option.is_external for option in options.values()] == [False, False, True]
