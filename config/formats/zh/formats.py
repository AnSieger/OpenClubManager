"""Both Chinese scripts accept Gregorian dates in their displayed notation."""

DATE_INPUT_FORMATS = ['%Y/%m/%d', '%Y-%m-%d', '%Y年%m月%d日']
DATETIME_INPUT_FORMATS = [
    f'{day} {clock}' for day in DATE_INPUT_FORMATS
    for clock in ('%H:%M', '%H:%M:%S', '%H:%M:%S.%f')
]
