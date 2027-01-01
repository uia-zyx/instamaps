import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import crypto from 'node:crypto';
import { nativeApiOrigin } from './build-web.mjs';

const base = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = p => readFileSync(path.join(base,p),'utf8');
const json = p => JSON.parse(read(p));

test('Native endpoint is an explicit reachable HTTPS origin, never an embedded remote app', () => {
  for(const [input,expected] of [['https://maps.example.org','https://maps.example.org'],['https://maps.example.org:8443/','https://maps.example.org:8443']]) assert.equal(nativeApiOrigin(input),expected);
  for(const value of [undefined,'','http://maps.example.org','https://user:pass@maps.example.org','https://maps.example.org/api','https://maps.example.org/?token=x','https://maps.example.org/#x','https://localhost','https://127.0.0.1','https://[::1]',' https://maps.example.org','javascript:alert(1)']) assert.throws(()=>nativeApiOrigin(value));
});
test('Capacitor uses pinned native dependencies, local origins and TLS enforcement',()=>{
  const p=json('package.json'),lock=json('package-lock.json'),cfg=json('capacitor.config.json');
  for(const name of ['core','android','ios','cli']) {
    assert.equal(p.dependencies?.['@capacitor/'+name]??p.devDependencies?.['@capacitor/'+name],'8.7.2');
    assert.equal(lock.packages['node_modules/@capacitor/'+name].version,'8.7.2');
    assert.match(lock.packages['node_modules/@capacitor/'+name].integrity,/^sha512-/);
  }
  assert.equal(cfg.webDir,'www');assert.equal(cfg.server.hostname,'localhost');assert.equal(cfg.server.androidScheme,'https');assert.equal(cfg.server.iosScheme,'capacitor');assert.equal(cfg.server.cleartext,false);
  assert.equal(cfg.server.url,undefined);assert.deepEqual(cfg.server.allowNavigation,[]);assert.equal(cfg.android.allowMixedContent,false);assert.equal(cfg.plugins.CapacitorHttp.enabled,false);
});
test('Both native targets use same bundle ID and request only user-initiated media permissions',()=>{
  const cfg=json('capacitor.config.json');
  const manifest=read('android/app/src/main/AndroidManifest.xml'),gradle=read('android/app/build.gradle'),project=read('ios/App/App.xcodeproj/project.pbxproj'),plist=read('ios/App/App/Info.plist');
  assert.ok(gradle.includes(cfg.appId));assert.ok(project.includes(cfg.appId));assert.ok(manifest.includes('android:usesCleartextTraffic="false"'));assert.ok(manifest.includes('android:allowBackup="false"'));
  assert.ok(manifest.includes('android.permission.CAMERA'));assert.ok(manifest.includes('android.permission.RECORD_AUDIO'));assert.ok(!manifest.includes('ACCESS_BACKGROUND_LOCATION'));assert.ok(!manifest.includes('MANAGE_EXTERNAL_STORAGE'));
  assert.ok(plist.includes('NSCameraUsageDescription'));assert.ok(plist.includes('NSMicrophoneUsageDescription'));assert.ok(!plist.includes('NSAllowsArbitraryLoads'));
  assert.ok(existsSync(path.join(base,'android/app/src/main/java/io/github/uiazyx/instamaps/MainActivity.java')));
});
test('Gradle wrapper jar is the verified upstream Capacitor template and distribution is checksummed',()=>{
  const jar=readFileSync(path.join(base,'android/gradle/wrapper/gradle-wrapper.jar'));
  assert.equal(crypto.createHash('sha256').update(jar).digest('hex'),'7d3a4ac4de1c32b59bc6a4eb8ecb8e612ccd0cf1ae1e99f66902da64df296172');
  assert.ok(read('android/gradle/wrapper/gradle-wrapper.properties').includes('distributionSha256Sum=94da89692fc3ca6d2d0ce6bb48548762ea0f1897ba444286f5c7f3759c7af651'));
});
