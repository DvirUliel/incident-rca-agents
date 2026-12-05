from sandbox_common.config import ServiceSettings


class GatewaySettings(ServiceSettings):
    orders_url: str = "http://localhost:8082"
    # Must stay above orders' own timeout to payments (2s), see OrdersSettings.payments_timeout_s.
    orders_timeout_s: float = 5.0
