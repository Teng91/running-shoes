// Offline for the browser suites: the local origin itself goes away, so an installed service worker
// has to serve the shell. Playwright's own offline switch also stops cached worker navigations in
// WebKit. Connections are refused (SPEC-173), never accepted and then dropped: WebKit answers a drop
// by reconnecting over and over, and sometimes left the last connection open without ever sending
// the request, which then hung until a timeout.
async function startOrigin(server) {
  const listen = port => new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', () => { server.off('error', reject); resolve(); });
  });
  await listen(0);
  const { port } = server.address();
  // Repeating the current state does nothing, so clean-up can always go offline.
  const setOffline = async offline => {
    if (offline === !server.listening) return;
    if (!offline) return listen(port);
    await new Promise(resolve => { server.close(resolve); server.closeAllConnections(); });
  };
  return { url: 'http://127.0.0.1:' + port, setOffline };
}

module.exports = { startOrigin };
