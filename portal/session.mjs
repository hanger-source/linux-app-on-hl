// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';

// The service runs inside the existing display server and Mac renderer.
// Web links and notifications use the bus without a document grant.
export function prepareFiles({ runtime, session, home, bus, features = [], openBrowser = true,
                               notifications = true, check }) {
  const operations = [...features];
  if (openBrowser) operations.push('browser');
  if (notifications) operations.push('notifications');
  if (!operations.length) return null;
  const library = path.join(runtime, 'share');
  const documents = path.join(session, 'documents');
  if (features.length) {
    for (const directory of [documents, path.join(documents, 'view'), path.join(documents, 'grants')])
      fs.mkdirSync(directory, { mode: 0o700 });
  }
  const options = { LAOH_PORTAL_FEATURES: operations.join(',') };
  return {
    displayArgs: ['-m', 'portal.guest'],
    displayBind: [library, '/opt/laoh:ro'],
    displayEnv: {
      ...options, LAOH_PORTAL_BUS: 'unix:path=' + bus,
      LAOH_PORTAL_SOCKET: '/run/sockets/files',
    },
    rendererEnv: {
      ...options, ...(features.length ? { LAOH_DOCUMENTS: documents, LAOH_GUEST_HOME: home } : {}),
      LAOH_PORTAL_SOCKET: path.join(session, 'run/sockets/files'),
      LAOH_PORTAL_CHECK: check ? '1' : '0',
    },
    guestBind: features.length ? documents + ':/run/doc:portal' : undefined,
  };
}
