from django.utils import formats, timezone
from django.utils.translation import gettext_lazy, gettext, override
from django.template.loader import render_to_string
from .pdf import render_pdf
from .logos import club_logo_bytes
from datetime import date
from decimal import Decimal


def _footer():
    return (gettext('OpenClubManager · Vermietung'), gettext('Seite %(page)s'), 'ltr')


def contract_context(contract):
    """Everything the rental_contract.html template needs. No snapshot — read live."""
    obj = contract.rentalBeginObjectCodeId
    cost = obj.rentalObjectCostId if obj and obj.rentalObjectCostId else None
    member = contract.memberId
    course = contract.courseNumber
    return {
        'language': contract.club and None or None,  # filled by caller via get_language()
        'agreement_number': str(contract.pk),
        'title': contract.get_title_display(),
        'renter': contract.nameRenter,
        'participant': contract.nameParticipant,
        'birthday': contract.birthday,
        'street': contract.street,
        'housenumber': contract.housenumber,
        'postcode': contract.postcode,
        'city': contract.city,
        'phone': contract.phone,
        'email': contract.email,
        'begin': contract.rentalBegin,
        'end': contract.rentalEnd,
        'object': obj,
        'object_description': obj.rentalObjectLabel if obj else '',
        'cost': cost,
        'member_number': member.number if member else '',
        'course_name': course.courseName if course else '',
        'deposit': contract.depositValue,
        'payment_method': contract.get_paymentMethod_display(),
        'editor_begin': contract.editorRentalBegin.get_full_name() if contract.editorRentalBegin else '',
        'editor_end': contract.editorRentalEnd.get_full_name() if contract.editorRentalEnd else '',
        'today': formats.date_format(timezone.localdate(), 'SHORT_DATE_FORMAT'),
    }


def _render(template, contracts, title, footer=None):
    def docs():
        for contract in contracts:
            with override('de'):  # see note below
                html = render_to_string(template, {'d': contract_context(contract)})
                yield html, club_logo_bytes(contract.club), footer or _footer()
    return render_pdf(docs(), title)


def render_contract(contracts):
    return _render('pdf/rental_contract.html', contracts, gettext('Mietvertrag'))


def render_booking_receipt(contracts):
    return _render('pdf/rental_booking_receipt.html', contracts, gettext('Buchungsbeleg'))


def render_return_slip(contracts):
    return _render('pdf/rental_return_slip.html', contracts, gettext('Rückgabeschein'))


def render_pickup_slip(contracts):
    return _render('pdf/rental_pickup_slip.html', contracts, gettext('Abholschein'))


def render_documents(contract):
    """One combined PDF: contract + receipt (+ return + pickup if skates)."""
    docs = [('pdf/rental_contract.html', gettext('Mietvertrag')),
            ('pdf/rental_booking_receipt.html', gettext('Buchungsbeleg'))]
    obj = contract.rentalBeginObjectCodeId
    # the old app only generated return/pickup for skates, i.e. when a SpindNummer
    # was absent. With no locker branch, the equivalent is: the object is not a
    # locker. Decide that from the model later — for now include them always and
    # let the template blank them if not applicable.
    docs += [('pdf/rental_return_slip.html', gettext('Rückgabeschein')),
             ('pdf/rental_pickup_slip.html', gettext('Abholschein'))]

    def sections():
        for template, _title in docs:
            with override('de'):
                html = render_to_string(template, {'d': contract_context(contract)})
                yield html, club_logo_bytes(contract.club), _footer()
    return render_pdf(sections(), gettext('Mietvertrag'))


def settlement_context(contract, settlement):
    ctx = contract_context(contract)
    ctx.update(settlement)
    return ctx


def render_settlement(contract, settlement):
    def docs():
        with override('de'):
            html = render_to_string('pdf/rental_settlement.html',
                                    {'d': settlement_context(contract, settlement)})
            yield html, club_logo_bytes(contract.club), _footer()
    return render_pdf(docs(), gettext_lazy('Abrechnung'))

def settle_contract(contract, end_date=None, already_paid=Decimal('0'), include_fee=True):
    """Compute the final settlement for a rental contract.

    Matches the old app: months = days // 30.4375, weeks = round(remaining_days / 7).
    The rate is the returned object's costIndex applied to the whole duration
    (per the decision that swaps don't get split rates).

    Returns a dict with line items and totals. Does NOT save the contract —
    the caller does that after showing/computing.
    """
    end_date = end_date or timezone.localdate()
    begin = contract.rentalBegin.date() if hasattr(contract.rentalBegin, 'date') else contract.rentalBegin
    delta_days = (end_date - begin).days
    if delta_days < 0:
        raise ValueError('end before begin')

    months = delta_days // 30.4375
    remaining_days = delta_days - months * 30.4375
    weeks = round(remaining_days / 7)

    obj = contract.rentalEndObjectCodeId or contract.rentalBeginObjectCodeId
    cost = obj.rentalObjectCostId if obj and obj.rentalObjectCostId else None

    lines = [(gettext_lazy('Kaution'), -contract.depositValue),]
    if already_paid:
        lines.append((gettext_lazy('Bereits bezahlt'), -already_paid))
    if cost:
        lines.append((gettext_lazy('Monatsgebühr'), Decimal(months) * cost.monthlyCost))
        lines.append((gettext_lazy('Wochengebühr'), Decimal(weeks) * cost.weeklyCost))
        if cost.feeAtReturn > 0.0 and include_fee:
            lines.append((gettext_lazy('Rückgabegebühr'), cost.feeAtReturn))
        else:
            lines.append((gettext_lazy('Rückgabegebühr'), 0.0))
    total = sum((amount for _, amount in lines), Decimal('0'))
    return {
        'lines': lines,
        'outstanding': total,
        'rental_cost': sum((v for _,v in lines if v > 0), Decimal('0')),
        'months': months,
        'weeks': weeks,
        'end_date': end_date
    }