# agents/testbench_agent/tools.py — the complete, restricted toolset of the
# Testbench agent, bundled so tests can inject fakes:
#
#   generator     testbench_generator.TestbenchGenerator       (LLM)
#   decider       testbench_decider.TestbenchDecider           (LLM, picks the next action)
#   skill_loader  testbench_skill_loader.TestbenchSkillLoader  (file-server MCP, read-only)
#   linter        testbench_linter.lint_testbench              (deterministic)
#   knowledge     testbench_knowledge.knowledge_for            (knowledge service, read-only:
#                 given the agent's state before every write, it returns known
#                 errors, earlier designs' files and reference text)
#
# Nothing here can run simulation/Vivado or write project files.

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from agents.testbench_agent.testbench_decider import TestbenchDecider
from agents.testbench_agent.testbench_generator import TestbenchGenerator
from agents.testbench_agent.testbench_knowledge import knowledge_for
from agents.testbench_agent.lint.testbench_linter import lint_testbench
from agents.testbench_agent.testbench_skill_loader import TestbenchSkillLoader

Linter = Callable[[dict, dict, dict], dict]
Knowledge = Callable[[dict], dict | None]   # the agent's state -> one look-up record, see testbench_knowledge.py


@dataclass
class TestbenchAgentTools:
    generator: TestbenchGenerator = field(default_factory=TestbenchGenerator)
    decider: TestbenchDecider = field(default_factory=TestbenchDecider)
    skill_loader: TestbenchSkillLoader = field(default_factory=TestbenchSkillLoader)
    linter: Linter = lint_testbench
    knowledge: Knowledge = knowledge_for
