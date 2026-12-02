from django.urls import path
from . import views
urlpatterns = [
    path('', views.home, name='home'),
    path('boards/<int:pk>/archive/', views.archive_list, name='archive_list'),
    path('tasks/<int:pk>/archive/', views.task_archive, name='task_archive'),
    path('boards/<int:pk>/settings/', views.board_settings, name='board_settings'),
    path('boards/<int:pk>/reports/', views.reports, name='reports'),
    path('boards/new/', views.board_create, name='board_create'),
    path('boards/<int:pk>/', views.board_detail, name='board'),
    path('boards/<int:board_id>/tasks/new/', views.task_edit, name='task_create'),
    path('boards/<int:board_id>/tasks/<int:pk>/', views.task_edit, name='task_edit'),
    path('tasks/<int:pk>/move/', views.task_move, name='task_move'),
    path('tasks/<int:pk>/history/', views.task_history, name='task_history'),
]
