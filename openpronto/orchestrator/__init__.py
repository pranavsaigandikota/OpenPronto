"""Experimental scheduling of several local models: routing, memory tiers, circuit breakers and a request queue.

The app does not use the engine. Only ``ledger_bridge`` is reachable, through an opt-in switch in Tools & MCP.
"""
from openpronto.orchestrator.adapters import (
    InferenceAdapter,
    MockAdapter,
    OllamaAdapter,
    OpenAICompatAdapter,
    VLLMAdapter,
)
from openpronto.orchestrator.circuit_breaker import (
    BreakerConfig,
    CircuitBreakerRegistry,
    SlidingWindowCircuitBreaker,
)
from openpronto.orchestrator.engine import OrchestratorEngine, create_pronto_orchestrator
from openpronto.orchestrator.loader import SingleFlightLoader
from openpronto.orchestrator.memory import TieredMemoryController
from openpronto.orchestrator.models import (
    AdapterError,
    CandidateScore,
    Capability,
    CapacityDegradedError,
    CircuitState,
    DeadlineExceededError,
    EvictionPlan,
    InferenceResponse,
    KVBlock,
    LagrangeMultipliers,
    MemoryConfig,
    ModelPool,
    ModelSpec,
    PrefixCacheEntry,
    ReasoningEffort,
    RequestSpec,
    ResidencyRecord,
    RoutingDecision,
    SLOTargets,
    TelemetryEvent,
)
from openpronto.orchestrator.queue import AgingPriorityQueue
from openpronto.orchestrator.router import ConstrainedUtilityRouter
from openpronto.orchestrator.telemetry import DualAscentUpdater, TelemetryCollector

__all__ = [
    "AdapterError",
    "AgingPriorityQueue",
    "BreakerConfig",
    "CandidateScore",
    "Capability",
    "CapacityDegradedError",
    "CircuitBreakerRegistry",
    "CircuitState",
    "ConstrainedUtilityRouter",
    "DeadlineExceededError",
    "DualAscentUpdater",
    "EvictionPlan",
    "InferenceAdapter",
    "InferenceResponse",
    "KVBlock",
    "LagrangeMultipliers",
    "MemoryConfig",
    "MockAdapter",
    "ModelPool",
    "ModelSpec",
    "OllamaAdapter",
    "OpenAICompatAdapter",
    "OrchestratorEngine",
    "PrefixCacheEntry",
    "ReasoningEffort",
    "RequestSpec",
    "ResidencyRecord",
    "RoutingDecision",
    "SLOTargets",
    "SingleFlightLoader",
    "SlidingWindowCircuitBreaker",
    "TelemetryCollector",
    "TelemetryEvent",
    "TieredMemoryController",
    "VLLMAdapter",
    "create_pronto_orchestrator",
]
