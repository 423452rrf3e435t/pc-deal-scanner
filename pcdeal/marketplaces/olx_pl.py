from pcdeal.marketplaces.base import DisabledAdapter


class OlxPlAdapter(DisabledAdapter):
    def __init__(self):
        super().__init__(
            "olx.pl",
            "Poland",
            "Disabled: robots disallows public q-search URLs, general terms could not be verified, and the Partner API requires approval and does not provide public catalog search.",
            "https://developer.olx.pl/api/doc",
            status="authorization_required",
        )
