#!/usr/bin/env node
'use strict';

import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');

const projectRoot = path.resolve(process.argv[2] || process.cwd());
const depsRoot = path.resolve(process.argv[3] || path.join(projectRoot, '.frontend-build'));
const modulePath = (...parts) => path.join(depsRoot, 'node_modules', ...parts);
const required = file => {
  if (!fs.existsSync(file)) throw new Error('Missing build dependency or source file: ' + file);
  return file;
};
const copy = (source, destination) => {
  required(source);
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  fs.copyFileSync(source, destination);
};
const statSize = file => fs.statSync(file).size;

async function main() {
  const babel = require(modulePath('@babel', 'core'));
  const presetReact = require(modulePath('@babel', 'preset-react'));
  const esbuild = require(modulePath('esbuild'));
  const docs = path.join(projectRoot, 'docs');
  const frontend = path.join(projectRoot, 'frontend');
  const assets = path.join(docs, 'assets');
  const vendor = path.join(assets, 'vendor');
  const fonts = path.join(assets, 'fonts');
  fs.mkdirSync(vendor, { recursive: true });
  fs.mkdirSync(fonts, { recursive: true });

  const jsxPath = required(path.join(frontend, 'dashboard.jsx'));
  const jsx = fs.readFileSync(jsxPath, 'utf8');
  const transformed = babel.transformSync(jsx, {
    filename: 'dashboard.jsx',
    configFile: false,
    babelrc: false,
    sourceType: 'script',
    comments: false,
    compact: true,
    presets: [[presetReact, { runtime: 'classic' }]]
  });
  const minifiedJs = await esbuild.transform(transformed.code, {
    loader: 'js',
    target: 'es2020',
    minify: true,
    legalComments: 'none'
  });
  const dashboardOut = path.join(assets, 'dashboard.js');
  fs.writeFileSync(dashboardOut, minifiedJs.code, 'utf8');

  const tailwindTemp = path.join(os.tmpdir(), 'tloomberg-tailwind-' + process.pid + '.css');
  const tailwindCli = required(modulePath('tailwindcss', 'lib', 'cli.js'));
  const tailwindResult = spawnSync(process.execPath, [
    tailwindCli,
    '-c', path.join(frontend, 'tailwind.config.cjs'),
    '-i', path.join(frontend, 'tailwind.input.css'),
    '-o', tailwindTemp,
    '--minify'
  ], { cwd: projectRoot, stdio: 'inherit' });
  if (tailwindResult.error) throw tailwindResult.error;
  if (tailwindResult.status !== 0) throw new Error('Tailwind CSS production build failed');
  required(tailwindTemp);

  const cssParts = [
    fs.readFileSync(tailwindTemp, 'utf8'),
    fs.readFileSync(required(path.join(docs, 'ui-refresh.css')), 'utf8'),
    fs.readFileSync(required(path.join(docs, 'brand-assets.css')), 'utf8')
  ];
  const minifiedCss = await esbuild.transform(cssParts.join('\n'), {
    loader: 'css',
    target: 'es2020',
    minify: true,
    legalComments: 'none'
  });
  const cssOut = path.join(assets, 'app.css');
  fs.writeFileSync(cssOut, minifiedCss.code, 'utf8');
  fs.rmSync(tailwindTemp, { force: true });

  copy(modulePath('react', 'umd', 'react.production.min.js'), path.join(vendor, 'react.production.min.js'));
  copy(modulePath('react-dom', 'umd', 'react-dom.production.min.js'), path.join(vendor, 'react-dom.production.min.js'));
  copy(modulePath('lightweight-charts', 'dist', 'lightweight-charts.standalone.production.js'), path.join(vendor, 'lightweight-charts.standalone.production.js'));
  copy(modulePath('vis-network', 'standalone', 'umd', 'vis-network.min.js'), path.join(vendor, 'vis-network.min.js'));
  copy(modulePath('vazirmatn', 'fonts', 'webfonts', 'Vazirmatn[wght].woff2'), path.join(fonts, 'vazirmatn-variable.woff2'));
  copy(modulePath('vazirmatn', 'OFL.txt'), path.join(fonts, 'OFL.txt'));

  const manifest = {
    build: 'tloomberg-pages-static-v1',
    generated: {
      dashboard_js_bytes: statSize(dashboardOut),
      app_css_bytes: statSize(cssOut),
      font_woff2_bytes: statSize(path.join(fonts, 'vazirmatn-variable.woff2')),
      react_js_bytes: statSize(path.join(vendor, 'react.production.min.js')),
      react_dom_js_bytes: statSize(path.join(vendor, 'react-dom.production.min.js')),
      lightweight_charts_js_bytes: statSize(path.join(vendor, 'lightweight-charts.standalone.production.js')),
      vis_network_js_bytes: statSize(path.join(vendor, 'vis-network.min.js'))
    }
  };
  manifest.generated.asset_set_sha256 = crypto.createHash('sha256')
    .update(JSON.stringify(manifest.generated)).digest('hex');
  fs.writeFileSync(path.join(assets, 'build-manifest.json'), JSON.stringify(manifest, null, 2) + '\n', 'utf8');
  process.stdout.write('Built static Pages assets: ' + JSON.stringify(manifest.generated) + '\n');
}

main().catch(error => {
  process.stderr.write((error && error.stack) ? error.stack + '\n' : String(error) + '\n');
  process.exitCode = 1;
});
