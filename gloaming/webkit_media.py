"""Keep WebKit's UI usable when the host audio plugin is missing."""

import logging

log = logging.getLogger(__name__)


def disable_media_if_audio_sink_missing(view) -> None:
    import gi

    try:
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
    except (ImportError, ValueError):
        # Without introspection, leave media available to WebKit.
        return

    Gst.init(None)
    if Gst.ElementFactory.find("autoaudiosink") is not None:
        return

    settings = view.get_settings()
    settings.set_enable_media(False)
    settings.set_enable_mediasource(False)
    settings.set_enable_webaudio(False)
    log.warning(
        "WebKit playback disabled: GStreamer autoaudiosink is missing. "
        "Install the GStreamer Good plugins (gst-plugins-good on Arch Linux) "
        "and the GStreamer Base plugins, then restart Gloaming."
    )
