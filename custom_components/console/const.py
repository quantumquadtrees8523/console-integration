"""Names and settings in one place."""

DOMAIN = "console"
NAME = "Console"
VERSION = "0.38.0"

AGENT_NAME = "Console"

# The router's models (OpenRouter ids). Console is built around two families, DeepSeek and GLM (owner,
# 2026-12-23): each has a quick one that answers everything it can, and a stronger one for after it fails or
# hands a hard case up. A house runs on one family and falls back on the other when it can't be reached.
MODEL_FLASH = "deepseek/deepseek-v4.1-flash"
MODEL_PRO = "deepseek/deepseek-v4-pro-0813"
GLM_FLASH = "z-ai/glm-5.3-flash"
GLM_PRO = "z-ai/glm-5.4"
MODEL_GPT_OSS = "openai/gpt-oss-120b"  # these two only when someone picks them in the chat (preferences.py)
MODEL_NEMOTRON = "nvidia/nemotron-3.5-super-vl"
FAMILIES = {"deepseek": (MODEL_FLASH, MODEL_PRO), "glm": (GLM_FLASH, GLM_PRO)}
MODEL_NAMES = {MODEL_FLASH: "DeepSeek V4.1 Flash", MODEL_PRO: "DeepSeek V4 Pro", GLM_FLASH: "GLM 5.3 Flash", GLM_PRO: "GLM 5.4",
               MODEL_GPT_OSS: "gpt-oss-120b", MODEL_NEMOTRON: "Nemotron 3.5 Super"}
MUST_THINK = (MODEL_GPT_OSS, GLM_FLASH)  # refused with thinking off (GLM on BaseTen, 2026-12-24): they get the least there is
EFFORT_FAST = "none"  # plain device commands: thinking off
EFFORT_FULL = "low"  # everything else: a little thinking
EFFORT_MEDIUM = "medium"  # only when someone picks it in the chat
EFFORT_HIGH = "high"  # everything else, when the household asked Console to think harder (preferences.py)
MODEL_TIMEOUT_S = 25
MODEL_TIMEOUT_HIGH_S = 90  # thinking hard takes longer than a plain answer
MAX_TOOL_ROUNDS = 8  # for a plain command
MAX_TOOL_ROUNDS_FULL = 24  # for everything else: a skill like welcome reads memory, the house and other skills

# When a request has gone on long enough, whichever comes first, the model gets one more call with no tools, to say what's
# done and what isn't. (Tested 2026-12-23: a model going round in circles made 48 calls for one request, cost 12 cents and did nothing.)
TURN_S = 150  # with somebody waiting
TURN_S_UNATTENDED = 900
TURN_USD = 0.10  # a tenth of the free month
SAME_AGAIN = 3  # the same call with the same answer, this many times: it's going in circles
WRAP_UP_S = 25
# Using a website for someone (browse.py): how long one stretch may take, its steps, what it may cost, and how much of
# the browser's own ten minutes has to be left to begin another.
BROWSE_S = 240
BROWSE_WHOLE_S = 720  # and all of it, when the person takes the browser over: its own ten minutes, and opening it
BROWSE_STEPS = 30
BROWSE_USD = 0.05
BROWSE_MARGIN_S = 20
TOOL_S = 60  # the least a tool gets: a backup takes most of a minute
# The most a provider may charge, in dollars per million tokens, when the fastest is chosen.
MAX_PRICE = {MODEL_FLASH: {"prompt": 0.35, "completion": 1.5}, MODEL_PRO: {"prompt": 1.5, "completion": 5.0},
             GLM_FLASH: {"prompt": 0.2, "completion": 0.8}, GLM_PRO: {"prompt": 1.7, "completion": 5.5},
             MODEL_GPT_OSS: {"prompt": 0.35, "completion": 0.8}, MODEL_NEMOTRON: {"prompt": 0.3, "completion": 1.0}}

OPENROUTER_URL = "https://openrouter.ai/api/v1"

# The routes a turn can take, in the order the router tries them.
ROUTE_LOCAL = "local"  # Home Assistant's own agent: no model, no internet
ROUTE_FAST = "flash_fast"  # Flash, thinking off
ROUTE_FULL = "flash"  # Flash, thinking low
ROUTE_PRO = "pro"  # Pro, after a failure or a hard case
ROUTE_FALLBACK = "fallback"  # the cloud agent couldn't be used; the person was told so
ROUTE_OTHER = "other_agent"  # another agent (Claude, through the MCP server) did it with Sunrise's tools
ROUTES = (ROUTE_LOCAL, ROUTE_FAST, ROUTE_FULL, ROUTE_PRO, ROUTE_FALLBACK, ROUTE_OTHER)

# Where a request came from (the Plan tab's "Where it went"). Kept on the box only.
PATH_CHAT = "chat"  # the chat card
PATH_VOICE = "voice"  # a voice speaker or satellite
PATH_ASSIST = "assist"  # Assist in Home Assistant's own app or the Companion app, someone signed in
PATH_SUGGESTIONS = "suggestions"  # the weekly suggested-routines run
PATH_STYLE = "style"  # the weekly reply-style run (style.py)
PATH_SETUP = "setup"  # setting up a service or device for someone (installer.py)
PATH_AUTOMATIONS = "automations"  # an automation or script asking the agent (conversation.process)
PATH_TAPS = "suggestion_taps"  # a tap on a suggested routine: runs at home, no AI
PATH_CLAUDE = "claude"  # Claude and other agents, through the MCP server
PATH_SUPPORT = "support"  # other agents' requests while support mode was on
PATHS = (PATH_CHAT, PATH_VOICE, PATH_ASSIST, PATH_SUGGESTIONS, PATH_STYLE, PATH_SETUP, PATH_AUTOMATIONS, PATH_TAPS, PATH_CLAUDE, PATH_SUPPORT)

# What each turn is counted as. Only these labels and their counts ever leave the box.
CATEGORIES = ("control", "status", "customization", "setup", "troubleshooting", "other")

# The allowance: the share of the month's cap at which the banner shows, and at which the cloud agent stops.
WARN_AT = 0.8
STOP_AT = 1.0

# What the house is on until the relay says otherwise.
DEFAULT_PLAN = {
    "tier": "free",
    "tier_name": "Free",
    "cap_usd": 1.0,
    "next": {"name": "Standard", "price": "$6.50 a month"},
    "contact": "Surya",
}

STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1
MONTHS_KEPT = 12

STATIC_URL = "/console_static"
PANEL_URL = "console"

LLM_API_SUNRISE = "sunrise"
LLM_API_ASSIST = "assist"

SUPPORT_DAYS = 7
