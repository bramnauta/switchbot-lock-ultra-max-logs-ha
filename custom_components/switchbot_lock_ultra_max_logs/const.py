"""Constants of SwitchBot Lock Ultra Max Logs."""

DOMAIN = "switchbot_lock_ultra_max_logs"

# The official SwitchBot Bluetooth integration, which may already have the key, and the names it uses.
SWITCHBOT_DOMAIN = "switchbot"
CONF_KEY_ID = "key_id"
CONF_ENCRYPTION_KEY = "encryption_key"
CONF_MODEL = "sensor_type"

# In the options: whether it reads by itself, on unless switched off.
CONF_AUTO_READ = "auto_read"

# In the form for the login: whether to keep it. Only then the username and password are in the entry.
CONF_KEEP_LOGIN = "keep_login"

SERVICE_READ = "read"
SERVICE_GET_OPENINGS = "get_openings"
SERVICE_GET_CREDENTIALS = "get_credentials"
SERVICE_SET_PERSON = "set_person"
EVENT_READ = "switchbot_lock_ultra_max_logs_read"
