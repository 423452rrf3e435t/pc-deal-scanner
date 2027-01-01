from pcdeal.marketplaces.base import DisabledAdapter


class OstaAdapter(DisabledAdapter):
    def __init__(self):
        super().__init__(
            "osta.ee",
            "Estonia",
            "Disabled: access rules could not be verified because the robots and terms pages deny automated access; fail-closed policy.",
            "https://www.osta.ee/robots.txt",
            status="rules_unavailable",
        )
