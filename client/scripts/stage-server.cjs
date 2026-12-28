// Copies the server's Python source, and DiffraLib's (from $DIFFRALIB_DIR or a
// diffralib checkout next to this one), into build-server/, which
// electron-builder bundles as resources/server (see "extraResources" in
// package.json). The built web client and Python caches are left out.
//
// A Node script rather than rm/cp/find so it also runs on Windows.

const fs = require('fs');
const path = require('path');

const src = path.resolve(__dirname, '..', '..', 'src', 'diffraview');
const dest = path.resolve(__dirname, '..', 'build-server');

const diffralibDir = process.env.DIFFRALIB_DIR
  || path.resolve(__dirname, '..', '..', '..', 'diffralib');
const diffralib = path.join(diffralibDir, 'src', 'diffralib');
if (!fs.existsSync(diffralib)) {
  console.error(`DiffraLib not found at ${diffralib}; set DIFFRALIB_DIR to a diffralib checkout`);
  process.exit(1);
}

function copy(from, to, skipWeb) {
  fs.cpSync(from, to, {
    recursive: true,
    filter: item => {
      const rel = path.relative(from, item).split(path.sep);
      return !(skipWeb && rel[0] === 'web') && !rel.includes('__pycache__');
    },
  });
}

fs.rmSync(dest, { recursive: true, force: true });
copy(src, path.join(dest, 'diffraview'), true);
copy(diffralib, path.join(dest, 'diffralib'), false);
