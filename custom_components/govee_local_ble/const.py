"""Constants for the Govee Local BLE integration."""

DOMAIN = "govee_local_ble"
PLATFORMS = ["light"]

CONF_ADDRESS = "address"
CONF_NAME = "name"
CONF_MODEL = "model"
CONF_RGB_MODE = "rgb_mode"
CONF_BRIGHTNESS_SCALE = "brightness_scale"
CONF_ENABLE_POLLING = "enable_polling"

MODEL_AUTO = "auto"
MODEL_H6022 = "H6022"
MODEL_R1630 = "R1630"
MODEL_H1630 = "H1630"

OFFICIAL_MODEL_NAMES = {
    MODEL_H6022: "Govee Table Lamp 2",
    MODEL_R1630: "Govee Lantern Floor Lamp S",
    MODEL_H1630: "Govee Lantern Floor Lamp",
}

RGB_MODE_RGBIC = "rgbic"
RGB_MODE_STANDARD = "standard"

BRI_SCALE_PERCENT = "percent"
BRI_SCALE_BYTE = "byte"

CHAR_UUID = "00010203-0405-0607-0809-0a0b0c0d2b11"
NOTIFY_CHAR_UUID = "00010203-0405-0607-0809-0a0b0c0d2b10"
ENCRYPTION_CHAR_UUID = "00010203-0405-0607-0809-0a0b0c0d2b12"
FRAME_DELAY_SEC = 0.05
POST_WRITE_FLUSH_SEC = 0.25
RECONNECT_COOLDOWN_SEC = 0.6
POLL_INTERVAL_SEC = 120

SCENES_FALLBACK = "scenes.json"
SCENES_BY_MODEL = {
    MODEL_H6022: "scenes_H6022.json",
    MODEL_R1630: "scenes_R1630.json",
    MODEL_H1630: "scenes_H1630.json",
}
