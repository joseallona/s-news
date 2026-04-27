import json
from django import forms
from .models import Topic
from .widgets import TagListWidget


class TagListField(forms.Field):
    def __init__(self, exclusion=False, **kwargs):
        kwargs.setdefault('required', False)
        super().__init__(widget=TagListWidget(exclusion=exclusion), **kwargs)

    def to_python(self, value):
        if not value:
            return []
        if isinstance(value, list):
            return value
        try:
            result = json.loads(value)
            return [str(t).strip() for t in result if str(t).strip()]
        except (json.JSONDecodeError, TypeError):
            return []

    def prepare_value(self, value):
        if isinstance(value, list):
            return json.dumps(value, ensure_ascii=False)
        return value or '[]'


class TopicAdminForm(forms.ModelForm):
    core_terms       = TagListField(label='Términos principales')
    entities         = TagListField(label='Entidades')
    related_concepts = TagListField(label='Conceptos relacionados')
    exclusion_terms  = TagListField(label='Términos de exclusión', exclusion=True)

    class Meta:
        model = Topic
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            ont = self.instance.ontology or {}
            self.initial['core_terms']       = ont.get('core_terms', [])
            self.initial['entities']         = ont.get('entities', [])
            self.initial['related_concepts'] = ont.get('related_concepts', [])
            self.initial['exclusion_terms']  = ont.get('exclusion_terms', [])
