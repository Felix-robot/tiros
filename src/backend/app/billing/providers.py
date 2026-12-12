"""支付通道。现在只有 manual（订单挂起，管理员确认收款后开通）；
微信支付、支付宝在商户号下来后实现 create/verify_callback，见 docs/pricing_and_costs.md。"""

from dataclasses import dataclass

from app.billing.models import Order


class PaymentNotConfigured(Exception):
    pass


@dataclass
class Checkout:
    """下单后前端要做的事：manual 只显示说明；以后的微信/支付宝给支付参数。"""

    kind: str  # manual | redirect | jsapi
    message: str
    payload: dict[str, str] | None = None


class PaymentProvider:
    name = ""

    def create(self, order: Order) -> Checkout:
        raise NotImplementedError

    def verify_callback(self, headers: dict[str, str], body: bytes) -> tuple[str, str]:
        """验签后返回 (order_id, provider_ref)；验签失败抛异常。"""
        raise NotImplementedError


class ManualProvider(PaymentProvider):
    name = "manual"

    def create(self, order: Order) -> Checkout:
        return Checkout(
            kind="manual",
            message="已记下你的开通申请，我们核对后会帮你开通，也可以直接用兑换码。",
        )

    def verify_callback(self, headers: dict[str, str], body: bytes) -> tuple[str, str]:
        raise PaymentNotConfigured("manual")


class WechatPayProvider(PaymentProvider):
    name = "wechatpay"

    def create(self, order: Order) -> Checkout:
        raise PaymentNotConfigured(self.name)

    def verify_callback(self, headers: dict[str, str], body: bytes) -> tuple[str, str]:
        raise PaymentNotConfigured(self.name)


class AlipayProvider(WechatPayProvider):
    name = "alipay"


PROVIDERS: dict[str, PaymentProvider] = {
    p.name: p for p in (ManualProvider(), WechatPayProvider(), AlipayProvider())
}


def get_provider(name: str) -> PaymentProvider:
    provider = PROVIDERS.get(name)
    if provider is None:
        raise PaymentNotConfigured(name)
    return provider
