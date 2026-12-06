"""Synthetic and adversarial transcript generators for simulation and benchmarking."""

from voxguard.simulation.generators import (
    GeneratedCall,
    build_long_transcript_call,
    generate_out_of_sample_calls,
    generate_synthetic_calls,
)

__all__ = [
    "GeneratedCall",
    "build_long_transcript_call",
    "generate_out_of_sample_calls",
    "generate_synthetic_calls",
]
