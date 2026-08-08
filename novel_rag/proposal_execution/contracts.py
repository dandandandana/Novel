"""Compatibility re-export of neutral Proposal execution contracts.

The canonical definitions live in ``novel_rag.proposal_shared.contracts`` so
that the Knowledge domain can consume them without importing the
``proposal_execution`` package.  New code should import from
``proposal_shared.contracts`` directly; this module exists only for existing
callers and may be removed after references are migrated.
"""

from ..proposal_shared.contracts import (
    DEFAULT_MAX_PROPOSAL_SOURCE_BYTES,
    MAX_PROPOSAL_SOURCE_BYTES,
    ProposalExecutionContext,
    ProposalExecutorProtocol,
    ProposalExecutionFailure,
    ProposalSource,
    ProviderProcessDiagnostics,
    validate_input_size,
    validate_proposal_source_size,
    validate_source_size,
)

__all__ = [
    'DEFAULT_MAX_PROPOSAL_SOURCE_BYTES',
    'MAX_PROPOSAL_SOURCE_BYTES',
    'ProposalExecutionContext',
    'ProposalExecutorProtocol',
    'ProposalExecutionFailure',
    'ProposalSource',
    'ProviderProcessDiagnostics',
    'validate_input_size',
    'validate_proposal_source_size',
    'validate_source_size',
]
