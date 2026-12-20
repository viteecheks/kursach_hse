from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path

from apps.catalog import views
from apps.catalog import blue

urlpatterns = [
    path("app/", blue.dashboard, name="blue_dashboard"),
    path("app/api/state/", blue.state, name="blue_state"),
    path("app/api/goals/", blue.goal_action, name="blue_goal_new"),
    path("app/api/goals/<int:pk>/", blue.goal_action, name="blue_goal"),
    path("app/api/savings/", blue.saving_action, name="blue_saving_new"),
    path("app/api/savings/<int:pk>/", blue.saving_action, name="blue_saving"),
    path("app/api/settings/", blue.settings_action, name="blue_settings"),
    path("app/api/events/<int:pk>/read/", blue.read_event, name="blue_event_read"),
    path("app/api/articles/<int:pk>/read/", blue.read_article, name="blue_article_read"),
    path("app/api/compare/<int:pk>/<int:product_id>/", blue.comparison, name="blue_comparison"),
    path("app/articles/<int:pk>/", blue.article, name="blue_article"),
    path("", views.index, name="index"),
    path("compare/<int:pk>/", views.index, name="compare"),
    path("savings/", views.savings, name="savings"),
    path("savings/add/", views.add, name="add"),
    path("profile/", views.profile, name="profile"),
    path("inbox/", views.inbox, name="inbox"),
    path("inbox/<int:pk>/read/", views.mark_read, name="mark_read"),
    path("offers/", views.choose_pair, name="choose_pair"),
    path("inbox/<int:pk>/offers/", views.choose_pair, name="due_choices"),
    path("inbox/<int:pk>/card/", views.pair, name="event_card"),
    path("inbox/<int:pk>/result/", views.pair, {"result": True}, name="event_result"),
    path("inbox/<int:pk>/offers/<int:product_id>/", views.pair, name="due_card"),
    path("inbox/<int:pk>/offers/<int:product_id>/result/", views.pair, {"result": True}, name="due_result"),
    path("offers/<int:contract_id>/<int:product_id>/", views.pair, name="pair_card"),
    path("offers/<int:contract_id>/<int:product_id>/result/", views.pair, {"result": True}, name="pair_result"),
    path("login/", auth.LoginView.as_view(template_name="catalog/login.html"), name="login"),
    path("logout/", auth.LogoutView.as_view(next_page="login"), name="logout"),
    path("admin/", admin.site.urls),
]
