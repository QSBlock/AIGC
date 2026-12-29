from .nodes import SeedAPIExtension


async def comfy_entrypoint() -> SeedAPIExtension:
    return SeedAPIExtension()


__all__ = ["SeedAPIExtension", "comfy_entrypoint"]
