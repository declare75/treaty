
from django import forms
from .models import CustomUser


class CustomUserForm(forms.ModelForm):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if self.instance.pk:
            self.fields["email"].disabled = True

    class Meta:
        model = CustomUser
        widgets = {
            "birthday": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "avatar": forms.FileInput(attrs={"accept": "image/*"}),
        }
        labels = {"birthday": "Дата рождения", "avatar": "Фото", "email": "Электронная почта",
                  "phone": "Телефон", "contact": "Контакт для связи", "middle_name": "Отчество",
                  "first_name": "Имя", "last_name": "Фамилия"}
        fields = [
            'avatar',
            'birthday',
            'phone',
            'contact',
            'email',
            'last_name',
            'first_name',
            'middle_name',
        ]

    def clean_last_name(self):
        last_name = self.cleaned_data.get('last_name')
        if not last_name:
            raise forms.ValidationError('Фамилия обязательна.')
        return last_name

    def clean_first_name(self):
        first_name = self.cleaned_data.get('first_name')
        if not first_name:
            raise forms.ValidationError('Имя обязательно.')
        return first_name
