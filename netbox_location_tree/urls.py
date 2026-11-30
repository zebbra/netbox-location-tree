from django.urls import path

from . import views

urlpatterns = [
    path('', views.TreeView.as_view(), name='tree'),
    path('children/<str:kind>/<int:pk>/', views.ChildrenView.as_view(), name='children'),
]
