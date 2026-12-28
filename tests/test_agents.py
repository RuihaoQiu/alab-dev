"""Claude Code and Codex use the same specialist briefs and skills."""

import re
import tomllib
from pathlib import Path

import pytest

from alab.paths import PROJECT_ROOT

AGENTS = PROJECT_ROOT / ".agents" / "agents"
CODEX = PROJECT_ROOT / ".codex" / "agents"
SKILLS = PROJECT_ROOT / ".agents" / "skills"
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
BRIEFS = sorted(AGENTS.glob("*.md"))
MODEL_ALIASES = {"opus", "sonnet", "haiku"}


def frontmatter(brief: Path) -> dict[str, str | list[str]]:
    """Read the flat `key: value` and `key:` + `  - item` frontmatter the briefs use."""
    fields: dict[str, str | list[str]] = {}
    match = FRONTMATTER.match(brief.read_text(encoding="utf-8"))
    assert match, f"{brief.name} has no frontmatter"
    key = ""
    for line in match[1].splitlines():
        if line.startswith("  - "):
            fields.setdefault(key, [])
            fields[key].append(line.removeprefix("  - ").strip())
        else:
            key, _, value = line.partition(":")
            if value.strip():
                fields[key] = value.strip()
    return fields


def test_the_team_has_its_research_and_calculation_agents() -> None:
    assert {"dft-agent", "research-agent", "md-agent", "ml-agent", "structure-agent"} <= {
        brief.stem for brief in BRIEFS
    }


@pytest.mark.parametrize("brief", BRIEFS, ids=lambda brief: brief.stem)
def test_agent_name_matches_its_file(brief: Path) -> None:
    assert frontmatter(brief).get("name") == brief.stem


@pytest.mark.parametrize("brief", BRIEFS, ids=lambda brief: brief.stem)
def test_agent_has_a_description(brief: Path) -> None:
    assert frontmatter(brief).get("description")


@pytest.mark.parametrize("brief", BRIEFS, ids=lambda brief: brief.stem)
def test_agent_preloads_only_skills_that_exist(brief: Path) -> None:
    missing = [
        skill
        for skill in frontmatter(brief).get("skills", [])
        if not (SKILLS / skill / "SKILL.md").is_file()
    ]
    assert missing == []


def test_ml_agent_uses_the_pretrained_potential_guide() -> None:
    brief = AGENTS / "ml-agent.md"
    assert "mlip-choice" in frontmatter(brief)["skills"]
    body = FRONTMATTER.sub("", brief.read_text(encoding="utf-8"))
    assert "`mlip-choice`" in body


def test_claude_code_finds_the_briefs() -> None:
    assert (PROJECT_ROOT / ".claude" / "agents").resolve() == AGENTS.resolve()


def test_codex_registers_every_specialist_and_keeps_research_at_the_top() -> None:
    specialists = {brief.stem for brief in BRIEFS} - {"research-agent"}
    assert {path.stem for path in CODEX.glob("*.toml")} == specialists
    rules = (PROJECT_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert ".agents/agents/research-agent.md" in rules


@pytest.mark.parametrize("path", sorted(CODEX.glob("*.toml")), ids=lambda p: p.stem)
def test_codex_uses_the_shared_brief_and_inherits_session_settings(path: Path) -> None:
    agent = tomllib.loads(path.read_text(encoding="utf-8"))
    assert set(agent) == {"name", "description", "developer_instructions"}
    assert agent["name"] == path.stem
    assert agent["description"].strip()
    instructions = agent["developer_instructions"]
    assert f".agents/agents/{path.stem}.md" in instructions
    assert "AGENTS.md" in instructions
    assert "skills" in instructions


@pytest.mark.parametrize("brief", BRIEFS, ids=lambda brief: brief.stem)
def test_agent_names_a_model_claude_code_knows(brief: Path) -> None:
    model = frontmatter(brief).get("model", "")
    assert model in MODEL_ALIASES or model.startswith("claude-")
