"""The three tools an agent reads its knowledge with.

Nothing from the library is put in the prompt up front — that is what kept
context windows from filling with documents nobody asked about. The agent
lists what it has, reads a short document whole, and searches the long ones.

Every call re-resolves which documents this agent may use right now
(OperationService.knowledge_for, which applies knowledge.access), so a
document taken away mid-conversation is gone on the next call.
"""
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from knowledge.engine.index import Doc, current


def text_of(source) -> str:
    return (source.extracted_text or source.content or '').strip()

# A part this size is about 10k tokens: enough to read a short document in
# one go, small enough that one read cannot crowd out the conversation.
PART_CHARS = 40_000


def _documents(agent_id):
    from agents.models import Agent
    from agents.operations import OperationService
    agent = Agent.objects.filter(pk=agent_id).select_related('team').first()
    if agent is None:
        return []
    return list(OperationService.knowledge_for(agent).order_by('name'))


def _parts(text: str) -> int:
    return max(1, -(-len(text) // PART_CHARS))


class _NoInput(BaseModel):
    pass


class ListKnowledgeTool(BaseTool):
    name: str = 'list_knowledge'
    description: str = (
        'List the documents in your knowledge: id, name, type and length. '
        'Call this first when a question might be answered by your documents.'
    )
    args_schema: Type[BaseModel] = _NoInput
    agent_id: int

    def _run(self, **kwargs) -> str:
        documents = _documents(self.agent_id)
        if not documents:
            return 'You have no documents in your knowledge.'
        lines = []
        for source in documents:
            text = text_of(source)
            if source.busy:
                size = 'still being read — try again shortly'
            elif not text:
                size = 'no readable text'
            else:
                size = (f'{_parts(text)} parts' if len(text) > PART_CHARS
                        else f'{len(text):,} characters')
            lines.append(f'- id: {source.slug} | {source.name} | '
                         f'{source.type_label} | {size}')
        return ('Your documents. Read short ones whole with read_knowledge; '
                'search long ones with search_knowledge.\n' + '\n'.join(lines))


class ReadKnowledgeInput(BaseModel):
    id: str = Field(..., description='The document id from list_knowledge.')
    part: int = Field(1, description='Which part of a long document, starting at 1.')


class ReadKnowledgeTool(BaseTool):
    name: str = 'read_knowledge'
    description: str = (
        'Read one of your documents by id. Long documents come in parts; '
        'ask for the next part only if you need it.'
    )
    args_schema: Type[BaseModel] = ReadKnowledgeInput
    agent_id: int

    def _run(self, id: str = '', part: int = 1, **kwargs) -> str:
        source = next((s for s in _documents(self.agent_id) if s.slug == id.strip()), None)
        if source is None:
            return f'No document with id "{id}" in your knowledge. Call list_knowledge.'
        text = text_of(source)
        if not text and source.busy:
            return f'"{source.name}" is still being read. Try again shortly.'
        if not text:
            return f'"{source.name}" has no readable text.'
        total = _parts(text)
        part = min(max(1, int(part or 1)), total)
        body = text[(part - 1) * PART_CHARS: part * PART_CHARS]
        header = f'{source.name}' + (f' — part {part} of {total}' if total > 1 else '')
        return f'{header}\n\n{body}'


class SearchKnowledgeInput(BaseModel):
    question: str = Field(..., description='What you need to find, in plain words.')


class SearchKnowledgeTool(BaseTool):
    name: str = 'search_knowledge'
    description: str = (
        'Search all of your documents for passages that answer a question. '
        'Each passage names the document it came from; cite it.'
    )
    args_schema: Type[BaseModel] = SearchKnowledgeInput
    agent_id: int

    def _run(self, question: str = '', **kwargs) -> str:
        documents = _documents(self.agent_id)
        if not documents:
            return 'You have no documents in your knowledge.'
        passages = current().search(
            [Doc(s.slug, s.name, text_of(s)) for s in documents], question)
        if not passages:
            return ('Nothing in your documents matches that. Try other words, '
                    'or say plainly that your documents do not cover it.')
        return '\n\n---\n\n'.join(
            f'[{p.name} (id: {p.slug})]\n{p.text}' for p in passages)


def tools_for(agent) -> list:
    """The knowledge tools, or none when the agent has nothing to read."""
    from agents.operations import OperationService
    if not OperationService.knowledge_for(agent).exists():
        return []
    return [ListKnowledgeTool(agent_id=agent.pk),
            ReadKnowledgeTool(agent_id=agent.pk),
            SearchKnowledgeTool(agent_id=agent.pk)]
