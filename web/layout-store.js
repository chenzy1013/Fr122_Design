const storage_key = "fr122-component-layout";

export function read_layout() {
  return JSON.parse(localStorage.getItem(storage_key)) ?? {};
}

export function save_layout(layout) {
  localStorage.setItem(storage_key, JSON.stringify(layout));
}

export function layout_is_custom(layout) {
  return Object.values(layout).some(fields => Object.keys(fields).length > 0);
}
