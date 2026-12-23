from .mikiri_runtime import MikiriLibrary

PROBE = None


def assets(bundle):
    return MikiriLibrary, bundle, bundle, bundle
