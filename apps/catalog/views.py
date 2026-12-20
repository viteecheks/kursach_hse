from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import render

from .models import Contract, Product
from .services import calculate


@login_required(login_url="admin:login")
def index(request):
    rows = []
    for contract in Contract.objects.filter(owner=request.user, active=True):
        for product in Product.objects.all():
            row = {"contract": contract, "product": product}
            try:
                version, result = calculate(contract, product)
            except ValidationError as exc:
                row["error"] = " ".join(exc.messages)
            else:
                row.update(version=version, keep=Decimal(result.keep_interest_kop) / 100,
                           switch=Decimal(result.switch_interest_kop) / 100,
                           delta=Decimal(result.delta_kop) / 100)
            rows.append(row)
    return render(request, "catalog/index.html", {"rows": rows})
