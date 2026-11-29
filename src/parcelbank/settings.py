from datetime import datetime

TITLE = '快递柜长占格调拨'
MODEL_LABEL = 'K 近邻回归'
TARGET_NAME = '预计占用小时'
CLASSIFIER = False
TARGET_MAX = 96
HIGH_FIRST = True
QUANTILE = None
EXPOSURE_LIMIT = 57.6
SIGNALS = (('scan_gap', '距入柜/小时', 0.0, 44.0), ('parcel_l', '包裹体积/L', 2.0, 52.0), ('rain_mm', '天气降雨/mm', 0.0, 36.0))
COHORTS = ('社区主柜', '边缘柜', '写字楼柜')
CROSS_FIELDS = (0, 2)
MIN_GROUP = 6
CHANNELS = ('柜型格口', '大件格', '接驳时段')
CHANNEL_LIMITS = (8, 7, 10)
CAPACITY_LABEL = '柜型格口'
AREA_LIMIT = 2
MAX_AREA_SHARES = {}
DEFAULT_BUDGET = 15
HISTORIC_SNAPSHOT_HOURS = 2.5
EMBARGO_HOURS = 48
VALIDATION_START = datetime.fromisoformat('2026-09-16T00:00:00+00:00')
EVALUATION_END = datetime.fromisoformat('2026-10-10T00:00:00+00:00')
FREEZE = datetime.fromisoformat('2026-10-15T12:00:00+00:00')
# 雨量断报：签发窗口内整片小区雨量读数不可用。断报期间柜口要么继续用雨量模型，
# 要么退回无雨量口径；是否弃用按小格/片区回验决定，不按全班一刀切。
RAIN_OUTAGE_HOLDOUT_MIN = 6
RAIN_OUTAGE_WORSE_RATIO = 1.25
RAIN_FREE_SIGNAL_INDICES = (0, 1)
RAIN_SIGNAL_INDEX = 2
