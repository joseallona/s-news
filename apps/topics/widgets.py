import json
from django import forms
from django.utils.html import escape, mark_safe

_JS = """
if (!window.__tagsWidgetReady) {
  window.__tagsWidgetReady = true;
  function _initTagsWidget(container) {
    var hidden   = container.querySelector('.tw-hidden');
    var input    = container.querySelector('.tw-input');
    var btn      = container.querySelector('.tw-btn');
    var pillsDiv = container.querySelector('.tw-pills');
    var isExcl   = container.dataset.exclusion === '1';

    var pillBg     = isExcl ? '#ffebee' : '#e3f2fd';
    var pillBorder = isExcl ? '#ef9a9a' : '#90caf9';
    var pillColor  = isExcl ? '#c62828' : '#1565c0';

    function get() {
      try { return JSON.parse(hidden.value || '[]'); } catch(e) { return []; }
    }
    function set(tags) {
      hidden.value = JSON.stringify(tags);
      render(tags);
    }
    function render(tags) {
      pillsDiv.innerHTML = '';
      tags.forEach(function(tag, i) {
        var pill = document.createElement('span');
        pill.style.cssText = 'display:inline-flex;align-items:center;border-radius:12px;' +
          'padding:2px 8px 2px 10px;margin:2px 2px 4px;font-size:12px;gap:4px;' +
          'background:' + pillBg + ';border:1px solid ' + pillBorder + ';color:' + pillColor;
        var txt = document.createElement('span');
        txt.textContent = tag;
        var x = document.createElement('button');
        x.type = 'button';
        x.innerHTML = '&times;';
        x.style.cssText = 'background:none;border:none;cursor:pointer;font-size:15px;' +
          'color:' + pillColor + ';padding:0;line-height:1;font-weight:bold;margin-left:1px';
        x.onclick = (function(idx) {
          return function() { var t = get(); t.splice(idx, 1); set(t); };
        })(i);
        pill.appendChild(txt);
        pill.appendChild(x);
        pillsDiv.appendChild(pill);
      });
    }
    function add() {
      var val = input.value.trim().toLowerCase();
      if (!val) return;
      var t = get();
      if (t.indexOf(val) === -1) { t.push(val); set(t); }
      input.value = '';
      input.focus();
    }
    btn.addEventListener('click', add);
    input.addEventListener('keydown', function(e) {
      if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); add(); }
    });
    render(get());
  }
  document.addEventListener('DOMContentLoaded', function() {
    document.querySelectorAll('.tags-widget').forEach(_initTagsWidget);
  });
}
"""


class TagListWidget(forms.Widget):
    template_name = 'django/forms/widgets/text.html'  # satisfies unfold's label_tag introspection

    def __init__(self, exclusion=False, **kwargs):
        super().__init__(**kwargs)
        self.exclusion = exclusion

    def render(self, name, value, attrs=None, renderer=None):
        if isinstance(value, list):
            json_value = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, str):
            json_value = value
        else:
            json_value = '[]'

        excl_attr = ' data-exclusion="1"' if self.exclusion else ''
        escaped = escape(json_value)

        return mark_safe(
            f'<div class="tags-widget" style="margin-top:4px"{excl_attr}>'
            f'  <div class="tw-pills" style="margin-bottom:6px;min-height:28px"></div>'
            f'  <div style="display:flex;gap:6px;align-items:center">'
            f'    <input class="tw-input" type="text" placeholder="Añadir término…"'
            f'           style="border:1px solid #ccc;border-radius:4px;padding:3px 8px;font-size:12px;width:200px">'
            f'    <button type="button" class="tw-btn"'
            f'            style="background:#1565c0;color:white;border:none;border-radius:4px;'
            f'                   padding:3px 10px;font-size:12px;cursor:pointer">+ Añadir</button>'
            f'  </div>'
            f'  <input class="tw-hidden" type="hidden" name="{name}" value="{escaped}">'
            f'</div>'
            f'<script>{_JS}</script>'
        )

    def value_from_datadict(self, data, files, name):
        return data.get(name, '[]')
