import tomllib

import pytest
from pydantic import ValidationError

from simple_rag.prompts import PromptError, load_prompt
from simple_rag.settings import load_model_profile, load_settings


def test_settings_take_the_declared_overrides(root, env):
    settings = load_settings(root, env)
    assert settings.retrieval.knowledge_base_id == "KB12345678"
    assert settings.aws_region == "us-east-1"


def test_missing_knowledge_base_id_fails_at_start(root):
    with pytest.raises(ValidationError):
        load_settings(root, {"AWS_REGION": "us-east-1"})


def test_unknown_setting_is_refused(root, env, tmp_path):
    (tmp_path / "config").mkdir()
    text = (root / "config" / "default.toml").read_text() + '\ntypo_setting = "x"\n'
    (tmp_path / "config" / "default.toml").write_text(text)
    with pytest.raises(ValidationError):
        load_settings(tmp_path, env)


def test_every_model_profile_sets_max_tokens_within_the_hub_cap(root):
    # Hub v75 model_request.max_tokens is 2048.
    for path in (root / "config" / "model_profiles").glob("*.toml"):
        profile = load_model_profile(root, path.stem)
        assert 1 <= profile.max_tokens <= 2048
        assert "max_tokens" in tomllib.loads(path.read_text())


def test_composer_fails_closed_on_placeholders(root):
    prompt = load_prompt(root, "answer", "v1")
    assert "Question: q" in prompt.compose_turn(sources="s", question="q")
    with pytest.raises(PromptError):
        prompt.compose_turn(question="q")
    with pytest.raises(PromptError):
        prompt.compose_turn(sources="s", question="q", extra="e")
