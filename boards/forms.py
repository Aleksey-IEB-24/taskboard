from django import forms
from django.contrib.auth import get_user_model
from .models import BoardColumn, Task


class BoardForm(forms.Form):
    title = forms.CharField(label='Название', max_length=200)
    description = forms.CharField(label='Описание', required=False, widget=forms.Textarea(attrs={'rows': 3}))


class TaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ['title', 'description', 'column', 'assignee', 'priority', 'due_at']
        labels = {'title': 'Название', 'description': 'Описание', 'column': 'Колонка', 'assignee': 'Исполнитель', 'priority': 'Приоритет', 'due_at': 'Срок'}
        widgets = {'description': forms.Textarea(attrs={'rows': 4}), 'due_at': forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'})}

    def __init__(self, *args, board, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['column'].queryset = BoardColumn.objects.filter(board=board)
        self.fields['assignee'].queryset = get_user_model().objects.filter(boardmember__board=board, is_active=True)
        self.fields['due_at'].input_formats = ['%Y-%m-%dT%H:%M']


class MemberForm(forms.Form):
    user = forms.ModelChoiceField(label='Пользователь', queryset=get_user_model().objects.none())

    def __init__(self, *args, board, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['user'].queryset = get_user_model().objects.filter(is_active=True).exclude(boardmember__board=board).order_by('username')


class ColumnForm(forms.Form):
    title = forms.CharField(label='Название', max_length=100)
    is_done = forms.BooleanField(label='Колонка завершенных задач', required=False)
