from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import ProfileForm, SavingForm
from .models import Contract, Notice, Product, Profile
from .services import current_version, evaluate


def page(request, name, **context):
    unread = Notice.objects.filter(contract__owner=request.user, read=False).count()
    return render(request, f"catalog/{name}.html", {"unread": unread, **context})


def holdings(user):
    return Contract.objects.filter(owner=user, active=True).select_related("product").order_by("-pk")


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
                case = evaluate(contract, version, profile, today)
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
        form.save()
        messages.success(request, "Настройки сохранены.")
        return redirect("profile")
    return page(request, "edit", form=form, title="Учебный профиль", button="Сохранить настройки")


@login_required
def savings(request):
    return page(request, "savings", contracts=holdings(request.user), today=timezone.localdate())


@login_required
def add(request):
    form = SavingForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.create(request.user)
        return redirect("savings")
    return page(request, "edit", form=form, title="Добавить сбережение", button="Добавить",
                saving=True)


@login_required
def inbox(request):
    notices = Notice.objects.filter(contract__owner=request.user).select_related(
        "contract", "version__decision__observation__product"
    ).order_by("-pk")
    return page(request, "inbox", notices=notices, profile=getattr(request.user, "profile", None))


@login_required
@require_POST
def mark_read(request, pk):
    notice = get_object_or_404(Notice, contract__owner=request.user, pk=pk)
    notice.read = True
    notice.save(update_fields=["read"])
    return redirect("inbox")
