"""Gregorian date and number formats for es-419 (Unicode CLDR)."""

DATE_FORMAT = 'j \\d\\e E \\d\\e Y'
TIME_FORMAT = 'g:i\u202fA'
DATETIME_FORMAT = 'j \\d\\e E \\d\\e Y \\a \\l\\a\\s g:i\u202fA'
SHORT_DATE_FORMAT = 'j/n/Y'
SHORT_DATETIME_FORMAT = 'j/n/Y, g:i\u202fA'
MONTH_DAY_FORMAT = 'j \\d\\e E'
YEAR_MONTH_FORMAT = 'E \\d\\e Y'
FIRST_DAY_OF_WEEK = 1
DECIMAL_SEPARATOR = '.'
THOUSAND_SEPARATOR = ','
NUMBER_GROUPING = 3
DATE_INPUT_FORMATS = ['%d/%m/%Y', '%d/%m/%y']
DATETIME_INPUT_FORMATS = ['%d/%m/%Y %H:%M', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y']
