"""Gregorian date and number formats for my-MM (Unicode CLDR)."""

DATE_FORMAT = 'Y E j'
TIME_FORMAT = 'G:i'
DATETIME_FORMAT = 'Y E j G:i'
SHORT_DATE_FORMAT = 'j/n/Y'
SHORT_DATETIME_FORMAT = 'j/n/Y G:i'
MONTH_DAY_FORMAT = 'E j'
YEAR_MONTH_FORMAT = 'Y E'
FIRST_DAY_OF_WEEK = 0
DECIMAL_SEPARATOR = '.'
THOUSAND_SEPARATOR = ','
NUMBER_GROUPING = 3
DATE_INPUT_FORMATS = ['%d/%m/%Y', '%d/%m/%y']
DATETIME_INPUT_FORMATS = ['%d/%m/%Y %H:%M', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y']
