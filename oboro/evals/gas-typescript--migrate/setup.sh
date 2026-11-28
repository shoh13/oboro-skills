set -e
cat > appsscript.json <<'EOF'
{
  "timeZone": "Asia/Tokyo",
  "runtimeVersion": "V8",
  "exceptionLogging": "STACKDRIVER",
  "webapp": { "executeAs": "USER_DEPLOYING", "access": "MYSELF" }
}
EOF
cat > .clasp.json <<'EOF'
{ "scriptId": "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefGHIJ", "rootDir": "." }
EOF
cat > Code.js <<'EOF'
function doGet(e) {
  const rows = SpreadsheetApp.getActive().getSheetByName('売上').getDataRange().getValues();
  return ContentService.createTextOutput(JSON.stringify(summarize(rows.slice(1))))
    .setMimeType(ContentService.MimeType.JSON);
}

function onOpen() {
  SpreadsheetApp.getUi().createMenu('集計').addItem('今月を集計', 'runMonthly').addToUi();
}

function runMonthly() {
  const sheet = SpreadsheetApp.getActive().getSheetByName('売上');
  const total = summarize(sheet.getDataRange().getValues().slice(1));
  SpreadsheetApp.getActive().getSheetByName('集計').getRange(1, 1).setValue(JSON.stringify(total));
}

// rows: [日付, 商品, 金額]
function summarize(rows) {
  const total = {};
  rows.forEach(([, item, amount]) => {
    total[item] = (total[item] || 0) + Number(amount);
  });
  return total;
}
EOF
git init -q
git add -A
git -c user.name=t -c user.email=t@example.invalid commit -qm init
