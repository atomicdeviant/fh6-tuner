'use strict';

let setManualProfiles = () => {};

function initManual(api, styles) {
  const panel = document.getElementById('manual-sheet');
  const control = id => document.getElementById('manual-' + id);
  const form = control('profile'), saved = control('saved'), confirm = control('confirm');
  const fields = new Map();
  let profiles = {}, profileKey = '', selected = '', sheet, busy = false, revision = 0;
  function node(tag, content) {
    const el = document.createElement(tag);
    if (content !== undefined) el.textContent = content;
    return el;
  }
  function field(group, name, label, options) {
    const wrapper = node('label', label);
    const input = Array.isArray(options) ? node('select') : node('input');
    input.name = name;
    if (Array.isArray(options)) {
      for (const option of options) {
        const [value, text] = Array.isArray(option) ? option : [option, option];
        input.add(new Option(text, value));
      }
      input.required = !input.value;
    } else {
      Object.assign(input, options);
    }
    wrapper.append(input);
    control(group).append(wrapper);
    fields.set(name, input);
    return input;
  }
  const car = (name, label, options) => field('car-fields', name, label, options);
  const measure = (min, max, step = 'any', required = true) => ({type:'number', min, max, step, required});
  car('name', 'Car and model year', {required:true, maxLength:100});
  car('build_name', 'Build label', {required:true, maxLength:100, defaultValue:'My build'});
  car('weight_kg', 'Weight (kg)', measure(350, 7000));
  car('front_percent', 'Front weight (%)', measure(20, 80));
  car('drivetrain', 'Drivetrain', [['', 'Choose…'], 'FWD', 'RWD', 'AWD']);
  car('compound', 'Tire compound', [['', 'Choose…'], 'stock', 'street', 'sport', 'semi-slick', 'slick', 'rally', 'offroad', 'drag', 'snow']);
  car('front_width', 'Front tire width (mm)', measure(100, 500, 1));
  car('rear_width', 'Rear tire width (mm)', measure(100, 600, 1));
  car('tire_diameter', 'Effective tire diameter (m)', measure(.4, 1.5));
  car('redline', 'Redline (rpm)', measure(2000, 25000));
  car('gears', 'Forward gears', measure(1, 10, 1));
  field('part-fields', 'transmission', 'Gearing adjustments', [['stock', 'Locked / unconfirmed'], ['sport', 'Final drive only'], ['race', 'Individual gears']]);
  field('part-fields', 'suspension', 'Adjustable suspension', [['stock', 'Locked / unconfirmed'], 'race', 'rally', 'drift']);
  for (const [key, label] of Object.entries({
    front_arb:'Front anti-roll bar', rear_arb:'Rear anti-roll bar', differential:'Differential',
    brakes:'Brakes', front_aero:'Front aero', rear_aero:'Rear aero',
  })) {
    const check = field('checks', key, label, {type:'checkbox'});
    check.parentNode.prepend(check);
  }
  field('limits', 'top_gear_ratio', 'Current top gear ratio', measure(.25, 6, 'any', false));
  for (const axle of ['Front', 'Rear']) {
    for (const [kind, unit] of [['spring','lb/in'], ['aero','lb']]) {
      for (const limit of ['min', 'max']) {
        field('limits', `${axle.toLowerCase()}_${kind}_${limit}`, `${axle} ${kind} ${limit} (${unit})`, measure(0, 5000, 'any', false));
      }
    }
  }
  for (const [key, item] of Object.entries(styles)) control('style').add(new Option(item.name, key));
  control('style').value = 'road';
  const status = message => { control('status').textContent = message; };
  function buttons() {
    saved.disabled = busy;
    control('generate').disabled = control('save').disabled = busy || !confirm.checked;
  }
  function invalidate() {
    revision++;
    sheet = null;
    control('output').hidden = true;
    buttons();
  }
  setManualProfiles = data => {
    profiles = Object.fromEntries(Object.entries(data || {}).filter(([, item]) => item.signature === 'manual'));
    const entries = Object.entries(profiles);
    const key = JSON.stringify(entries.map(([id, item]) => [id, item.saved_at]));
    if (key === profileKey) return;
    profileKey = key;
    saved.replaceChildren(new Option('New build', ''), ...entries.map(([id, item]) =>
      new Option(`${item.profile.name} / ${item.profile.build_name}`, id)));
    saved.value = selected;
  };
  saved.addEventListener('change', () => {
    selected = saved.value;
    const profile = profiles[selected]?.profile || {};
    for (const [name, input] of fields) {
      if (input.type === 'checkbox') input.checked = profile[name] === true;
      else input.value = profile[name] ?? (input.tagName === 'SELECT' ? input.options[0].value : input.defaultValue);
    }
    confirm.checked = false;
    status('');
    invalidate();
  });
  form.addEventListener('input', event => {
    if (fields.has(event.target.name)) confirm.checked = false;
    status('');
    invalidate();
  });
  function render(result) {
    sheet = result;
    control('sheet-title').textContent = `${result.style_name} / ${result.profile.name}`;
    control('units').textContent = result.recommended_units;
    control('pages').replaceChildren(...result.sections.map(page => {
      const section = node('section'), list = node('dl');
      for (const row of page.rows) list.append(node('dt', row.label), node('dd', row.value));
      section.append(node('h4', page.title), list, node('p', page.reason));
      return section;
    }));
    control('notes').replaceChildren();
    for (const [title, items] of [['Locked or unconfirmed', result.locked], ['Warnings and assumptions', [...result.warnings, ...result.assumptions]]]) {
      if (!items.length) continue;
      const list = node('ul');
      list.append(...items.map(item => node('li', item)));
      control('notes').append(node('h4', title), list);
    }
    control('output').hidden = false;
  }
  async function submit(save) {
    if (busy || !form.reportValidity()) return;
    const current = revision;
    const profile = Object.fromEntries(Array.from(fields, ([key, input]) =>
      [key, input.type === 'checkbox' ? input.checked : input.value]));
    busy = true; buttons();
    try {
      const body = {signature:'manual', confirmed:confirm.checked, profile, style:control('style').value};
      if (save) {
        const result = await api('/api/profiles', {...body, id:selected || null});
        selected = result.id;
        status('Build saved on this PC.');
      } else {
        const result = await api('/api/tune', body);
        if (current === revision) {
          render(result);
          status('Tune sheet ready.');
        }
      }
    } catch (error) { status(error.message); }
    finally { busy = false; buttons(); }
  }
  form.addEventListener('submit', event => { event.preventDefault(); submit(false); });
  control('save').addEventListener('click', () => submit(true));
  control('copy').addEventListener('click', async () => {
    if (!sheet) return;
    try { await navigator.clipboard.writeText(sheet.text); status('Tune sheet copied.'); }
    catch { status('Clipboard unavailable. Download the text instead.'); }
  });
  control('download').addEventListener('click', async () => {
    if (!sheet) return;
    try {
      const file = await api('/api/export', {name:sheet.profile.name, text:sheet.text});
      const link = node('a');
      link.href = file.url;
      link.download = file.filename;
      link.click();
      status('Text export ready.');
    } catch (error) { status(error.message); }
  });
  panel.hidden = false;
}
