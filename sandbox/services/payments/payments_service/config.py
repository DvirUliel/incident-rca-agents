from sandbox_common.config import ServiceSettings


class PaymentsSettings(ServiceSettings):
    # Normal round trip to the external provider, picked at random per charge.
    provider_min_latency_s: float = 0.03
    provider_max_latency_s: float = 0.12
    # Above this, the provider is considered slow and we log a warning.
    slow_provider_threshold_s: float = 1.0
