from datetime import timedelta
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.decorators.http import require_POST

from .access import visible_notices
from .forms import ProfileForm, SavingForm
from .models import Contract, PairCheck, Product, Profile
from .status import monitoring_status
from .services import SourceDenied, current_version, evaluate


def page(request, name, *, status=200, **context):
    if "notices" in context:
        unread = sum(not n.read for n in context["notices"])
    else:
        unread = visible_notices(request.user, timezone.now()).filter(read=False).count()
    response = render(request, f"catalog/{name}.html", {"unread": unread, **context}, status=status)
    add_never_cache_headers(response)
    return response


def holdings(user):
    return Contract.objects.filter(owner=user, active=True).select_related("product").order_by("-pk")


def _current_case(contract, version, profile, today):
    if profile and profile.monitor and PairCheck.objects.filter(
            contract=contract, product_id=version.decision.observation.product_id,
            outcome=PairCheck.Outcome.ERROR, attempted_at__gte=version.decision.decided_at).exists():
        raise ValidationError("Последняя проверка не завершена. Дождитесь следующего прохода.")
    return evaluate(contract, version, profile, today)


@login_required
def index(request, pk=None):
    now = timezone.now()
    today = timezone.localdate(now)
    profile = getattr(request.user, "profile", None)
    contracts = holdings(request.user)
    if pk is not None:
        contracts = [get_object_or_404(contracts, pk=pk)]
    rows = []
    for contract in contracts:
        for product in Product.objects.all().order_by("pk"):
            row = {"contract": contract, "product": product}
            try:
                version = current_version(product, now)
                case = _current_case(contract, version, profile, today)
            except SourceDenied:
                row.update(product="Предложение недоступно",
                           error="Разрешение источника отсутствует или истекло.")
            except ValidationError as exc:
                row["error"] = " ".join(exc.messages)
            else:
                result = case.result
                row.update(version=version, case=case, result=result,
                           keep_total=contract.principal_kop + result.keep_interest_kop,
                           switch_total=contract.principal_kop + result.switch_interest_kop)
            rows.append(row)
    return page(request, "index", rows=rows, today=today, profile=profile)


@login_required
def profile(request):
    current = getattr(request.user, "profile", None) or Profile(owner=request.user)
    form = ProfileForm(request.POST if request.method == "POST" else None, instance=current)
    if request.method == "POST" and form.is_valid():
        if form.has_changed():
            current.settings_changed_at = timezone.now()
        form.save()
        messages.success(request, "Настройки сохранены.")
        return redirect("profile")
    today = timezone.localdate()
    count = sum(not c.maturity or c.maturity > today for c in holdings(request.user))
    return page(request, "edit", form=form, title="Учебный профиль", button="Сохранить настройки",
                count=count, example_target=today + timedelta(days=90))


@login_required
def savings(request):
    return page(request, "savings", contracts=holdings(request.user), today=timezone.localdate())


@login_required
def add(request):
    draft = request.session.get("saving_draft")
    post = request.method == "POST"
    action = request.POST.get("action", "preview")
    if post and action in ("save", "edit", "cancel"):
        if not draft or draft["owner"] != request.user.pk or draft["id"] != request.POST.get("token"):
            messages.warning(request, "Эта сверка уже завершена или устарела. Проверьте сбережения.")
            return redirect("savings")
        request.session.pop("saving_draft")
        if action == "cancel":
            return redirect("savings")
        form = SavingForm(draft["fields"])
        if action == "save" and form.is_valid():
            contract = form.create(request.user, draft["id"])
            messages.success(request, f"{contract.get_kind_display()} № {contract.pk} сохранён. "
                                      "Проверьте общие настройки.")
            return redirect("profile")
    else:
        initial = {}
        example = request.GET.get("example")
        if not post and example in ("daily", "fixed"):
            today = timezone.localdate()
            initial = dict(kind=example, amount=100000, rate=11, opened=today - timedelta(days=90))
            if example == "fixed":
                initial.update(rate=16, maturity=today + timedelta(days=90), early=0)
        form = SavingForm(request.POST if post else None, initial=initial)
        if post and form.is_valid():
            token = uuid4().hex
            fields = {k: form.data[k] for k in form.fields if k in form.data}
            request.session["saving_draft"] = {"id": token, "owner": request.user.pk, "fields": fields}
            return page(request, "confirm", draft=form.cleaned_data, token=token)
    if form.errors:
        first = next((name for name in form.errors if name in form.fields), None)
        if first:
            form.fields[first].widget.attrs["autofocus"] = True
    return page(request, "edit", form=form, title="Добавить сбережение", button="Сверить условия",
                saving=True)


@login_required
def inbox(request):
    notices = visible_notices(request.user, timezone.now()).select_related(
        "contract", "version__decision__observation__product"
    ).order_by("-pk")
    profile = getattr(request.user, "profile", None)
    notices = list(notices)
    origin = request.GET.get("return_to")
    if origin and not any(str(item.pk) == origin for item in notices):
        messages.info(request, "Уведомление больше недоступно.")
    return page(request, "inbox", notices=notices, today=timezone.localdate(),
                profile=profile, status_info=monitoring_status(request.user, profile))


@login_required
@require_POST
def mark_read(request, pk):
    if not visible_notices(request.user, timezone.now()).filter(pk=pk).update(read=True):
        return page(request, "missing", status=404)
    return redirect(reverse("inbox") + f"#event-{pk}")


def _event(request, pk, now):
    return visible_notices(request.user, now).select_related(
        "contract", "version__decision__observation__product"
    ).filter(pk=pk).first()


@login_required
def choose_pair(request, pk=None):
    """02. Выбор только из своих договоров и доступных продуктов."""
    now = timezone.now()
    event = _event(request, pk, now) if pk is not None else None
    if pk is not None and event is None:
        return page(request, "missing", status=404)
    contracts = holdings(request.user)
    if event:
        if event.kind != "due":
            raise Http404
        contracts = contracts.filter(pk=event.contract_id)
    products = []
    for product in Product.objects.order_by("pk"):
        try:
            current_version(product, now)
        except ValidationError:
            continue
        products.append(product)
    return page(request, "choose", contracts=contracts, products=products,
                event=event, today=timezone.localdate(now))


@login_required
def pair(request, pk=None, contract_id=None, product_id=None, result=False):
    """05 и 06 получают одно и то же состояние пары заново при каждом GET."""
    now = timezone.now()
    today = timezone.localdate(now)
    event = _event(request, pk, now) if pk is not None else None
    if pk is not None and event is None:
        return page(request, "missing", status=404)
    if event:
        if event.kind == "due":
            if product_id is None:
                raise Http404
        else:
            if product_id is not None:
                raise Http404
            product_id = event.version.decision.observation.product_id
        contract = event.contract
    else:
        contract = get_object_or_404(Contract, pk=contract_id, owner=request.user)
    profile = getattr(request.user, "profile", None)
    context = dict(contract=contract, event=event, today=today, profile=profile, calculated_at=now)
    if event:
        context["back"] = reverse("inbox") + f"?return_to={event.pk}#event-{event.pk}"
        args = [pk, product_id] if event.kind == "due" else [pk]
        route = "due" if event.kind == "due" else "event"
    else:
        context["back"] = reverse("choose_pair")
        args = [contract_id, product_id]
        route = "pair"
    context["card_url"] = reverse(route + "_card", args=args)
    context["result_url"] = reverse(route + "_result", args=args)
    if not contract.active or (contract.maturity and contract.maturity <= today):
        context["ended"] = True
    else:
        if contract.maturity:
            days = (contract.maturity - contract.opened).days
            context.update(left=(contract.maturity - today).days,
                           elapsed=max(0, (today - contract.opened).days), days=days)
        product = get_object_or_404(Product, pk=product_id)
        try:
            version = current_version(product, now)
        except SourceDenied:
            context["error"] = "Предложение недоступно. Разрешение отсутствует или истекло."
        except ValidationError:
            context["error"] = "Нет свежей подтверждённой версии. Повторите проверку позже."
        else:
            context.update(product=product, version=version)
            try:
                case = _current_case(contract, version, profile, today)
            except ValidationError as exc:
                context["error"] = " ".join(exc.messages)
            else:
                r = case.result
                context.update(case=case, r=r, keep=contract.principal_kop + r.keep_interest_kop,
                               switch=contract.principal_kop + r.switch_interest_kop)
    return page(request, "result" if result else "card", **context)
