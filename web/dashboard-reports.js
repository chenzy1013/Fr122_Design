function open_store() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("fr122-course-design", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("reports");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function report_request(mode, action) {
  const db = await open_store();
  try {
    return await new Promise((resolve, reject) => {
      const transaction = db.transaction("reports", mode);
      const request = action(transaction.objectStore("reports"));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

function save_report(record) {
  return report_request("readwrite", store => {
    store.put(record, record.key);
    return store.put(record.key, "latest");
  });
}

async function read_report(key) {
  if (key === "latest") key = await report_request("readonly", store => store.get("latest"));
  return key ? report_request("readonly", store => store.get(key)) : undefined;
}

async function saved_cases() {
  const keys = await report_request("readonly", store => store.getAllKeys());
  return keys.filter(key => key !== "latest");
}

function requested_case() {
  return new URLSearchParams(location.search).get("case");
}

export { read_report, requested_case, save_report, saved_cases };
