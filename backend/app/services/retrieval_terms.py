"""The planner and the evidence matcher must agree on the extent of a quantity."""

NUMBER_PATTERN = r"[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
UNIT_PATTERN = (
    r"[kKMGTPE]?i?[Bb](?:/(?:s|秒)|ps)?|[µμmnpkKMG]?(?:Hz|Wh|Ah|Pa|bps|[sWAVJmglL])"
    r"|us|°[CF]|℃|℉|%|‰|毫秒|秒钟?|分钟|个?小时|个月|个?星期|个?工作日|自然日|天|周|年"
    r"|倍|万元|元|字节|(?:[毫千万兆]?瓦(?:时|小时)?)|(?:[毫微千]?克|公斤)|[毫微]?升(?!级|高|温|至|到|降|值|幅|了)|"
    r"(?:平方|立方)?[毫微厘千纳]?米|公里|微秒|纳秒|[名个]?用户|个?人|台|次|份"
)
