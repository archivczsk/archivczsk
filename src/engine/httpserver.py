# -*- coding: UTF-8 -*-
import threading
import json, os

from .tools.logger import log
from Components.config import config
from ..py3compat import *
from .usage import UsageStats
import traceback
import time
from .license import ArchivCZSKLicense
from .tools.util import set_thread_name
from .bgservice import run_in_reactor
from ..settings import HTML_PATH

try:
	from socketserver import ThreadingMixIn
	from http.server import HTTPServer, BaseHTTPRequestHandler
except:
	from SocketServer import ThreadingMixIn
	from BaseHTTPServer import HTTPServer, BaseHTTPRequestHandler

# #################################################################################################

class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
	def __init__(self, root, fallback, *args, **kwargs):
		if issubclass(ThreadedHTTPServer, object):
			super(ThreadedHTTPServer, self).__init__(*args, **kwargs)
		else:
			# ThreadingMixIn doesn't have __init__ in python2, so skip calling it
			# ThreadingMixIn.__init__(self)
			HTTPServer.__init__(self, *args, **kwargs)

		self.root = root
		self.fallback = fallback
		self.developer_mode = ArchivCZSKLicense.get_instance().check_level(ArchivCZSKLicense.LEVEL_DEVELOPER)

	# #################################################################################################

	def handle_error(self, request, client_address):
		if self.developer_mode:
			tb = traceback.format_exc()
			if not tb.endswith( ('Connection reset by peer\n', 'Broken pipe\n',) ):
				log.error("Failed to process request from %s\n%s" % (client_address, tb))

# #################################################################################################

class AddonHttpRequestHandler(object):

	@staticmethod
	def addonIdToEndpoint( addon_id ):
		if addon_id.startswith('plugin.video.'):
			name = addon_id[13:]
		elif addon_id.startswith('script.module.'):
			name = addon_id[14:]
		elif addon_id.startswith('tools.'):
			name = addon_id[6:]
		else:
			name = addon_id

		return name.replace('.', '-').replace('_', '-')

	# #################################################################################################

	def __init__(self, addon):
		self.name = AddonHttpRequestHandler.addonIdToEndpoint(addon.id)
		self.addon = addon
		self.prefix_len = len(self.name)+2

	# #################################################################################################

	def __to_bytes(self, data):
		if isinstance(data, unicode):
			return data.encode('utf-8')

		return data

	# #################################################################################################

	def get_endpoint(self, request, relative=False):
		if relative:
			return "/%s" % self.name
		else:
			host = request.headers.get('Host').split(':')
			server_name = host[0]
			server_port = host[1] if len(host) > 1 else request.server.server_port
			return "http://%s:%s/%s" % (server_name, server_port, self.name)

	# #################################################################################################

	def reply_error404(self, request):
		request.send_response(404)
		request.send_header("content-type", "text/html")
		data = "<html><head><title>archivCZSK</title></head><body><h1>Error 404: addon %s has not set any response</h1><br />The requested URL was not found on this server.</body></html>" % self.name
		return self.__to_bytes(data)

	# #################################################################################################

	def reply_error500(self, request):
		request.send_response(500)
		request.send_header("content-type", "text/html")
		data = "<html><head><title>archivCZSK</title></head><body><h1>Error 500: addon %s failed</h1><br />Internal server error</body></html>" % self.name
		return self.__to_bytes(data)

	# #################################################################################################

	def reply_redirect(self, request, redirect_url ):
		# if redirect URL points to localhost endpoint but the request is coming to a different endpoint, rewrite the URL to use the request's endpoint
		localhost_endpoint = "http://127.0.0.1:%s/%s" % (request.server.server_port, self.name)
		request_endpoint = self.get_endpoint(request)

		if redirect_url.startswith(localhost_endpoint) and localhost_endpoint != request_endpoint:
			redirect_url = request_endpoint + redirect_url[len(localhost_endpoint):]

		request.send_response(302)
		request.send_header("Location", redirect_url)
		request.send_header("content-type", "text/plain")
		return None

	# #################################################################################################

	def reply_ok(self, request, data, content_type=None, raw=False ):
		request.send_response(200)
		if content_type:
			request.send_header("content-type", content_type )

		if raw:
			return data
		else:
			return self.__to_bytes(data)

	# #################################################################################################

	def get_relative_path(self, request ):
		return request.path[self.prefix_len:]

	# #################################################################################################

	def render(self, request):
		UsageStats.get_instance().addon_http_call(self.addon)
		# if addon wants to handle requests more flexible, then it can override this function
		# function for endpoint needs to be named P_endpoint GET requests (inspired by openwebif) and P_POST_endpoint for POST requests

		path_full = self.get_relative_path( request )
		path = path_full.split('/')[0]
		method = request.command.upper()
		method = '{}_'.format(method) if method != 'GET' else ''
		if len(path):
			func = getattr(self, "P_{}{}".format(method, path), None)

			if callable(func):
				try:
					return self.__to_bytes((func(request, path_full[len(path)+1:])))
				except:
					log.error("Error by handling HTTP request for path %s:\n%s" % (path_full, traceback.format_exc()))
					return self.reply_error500(request)

		return self.__to_bytes(self.default_handler( request, path_full ))

	# #################################################################################################

	def default_handler(self, request, path_full ):
		# this is default handler, when request is not processed by named endpoint - it mostly prints error message
		request.send_response(404)
		request.send_header("content-type", "text/plain; charset=utf-8")
		data = "Error 404: addon %s has no handler for path %s\n" % (self.name, path_full)
		return self.__to_bytes(data)

	# #################################################################################################

	def run_in_reactor(self, fn, *args, **kwargs):
		run_in_reactor(fn, *args, **kwargs)

# #################################################################################################

class ArchivCZSKReloadHandler(object):
	def render(self, request):
		from ..archivczsk import ArchivCZSK
		ArchivCZSK.reload_needed(True)
		request.send_response(200)
		request.send_header("content-type", "text/plain; charset=utf-8")
		return b'Reload activated\n'

# #################################################################################################

class ArchivCZSKE2ReloadHandler(object):
	def render(self, request):
		from Components.PluginComponent import plugins
		from Tools.Directories import resolveFilename, SCOPE_PLUGINS
		plugins.readPluginList(resolveFilename(SCOPE_PLUGINS))
		request.send_response(200)
		request.send_header("content-type", "text/plain; charset=utf-8")

		return b'E2 reload activated\n'

# #################################################################################################

class ArchivCZSKUpdateHandler(object):
	def render(self, request):
		from .updater import HeadlessUpdater
		HeadlessUpdater.get_instance().check_updates(True)
		request.send_response(200)
		request.send_header("content-type", "text/plain; charset=utf-8")

		return b'Update finished\n'

# #################################################################################################

class ArchivCZSKAddonsSettingsHandler(object):
	METHODS=['GET', 'POST']

	def __to_bytes(self, data):
		if isinstance(data, unicode):
			return data.encode('utf-8')

		return data

	# #################################################################################################

	def reply_error500(self, request):
		request.send_response(500)
		request.send_header("content-type", "text/html")
		data = "<html><head><title>archivCZSK</title></head><body><h1>Error 500: settings failed</h1><br />Internal server error</body></html>"
		return self.__to_bytes(data)

	# #################################################################################################

	def reply_ok(self, request, data, content_type=None, raw=False, headers={}):
		request.send_response(200)
		if content_type:
			request.send_header("content-type", content_type )

		for key, value in headers.items():
			request.send_header(key, value)

		if raw:
			return data
		else:
			return self.__to_bytes(data)

	# #################################################################################################

	def get_relative_path(self, request ):
		return request.path[len(request.path.split('/',2)[1])+2:]

	# #################################################################################################

	def render(self, request):
		path_full = self.get_relative_path( request )
		path = path_full.split('/')[0]
		method = request.command.upper()
		method = '{}_'.format(method) if method != 'GET' else ''

		if len(path):
			func = getattr(self, "P_{}{}".format(method, path), None)

			if callable(func):
				try:
					return self.__to_bytes((func(request, path_full[len(path)+1:])))
				except:
					log.error("Error by handling HTTP request for path %s:\n%s" % (path_full, traceback.format_exc()))
					return self.reply_error500(request)

		return self.__to_bytes(self.default_handler( request, path_full ))

	# #################################################################################################

	def default_handler(self, request, path_full ):
		if path_full == '' and request.command.upper() == 'GET':
			with open(os.path.join(HTML_PATH, 'addons_config.html'), 'rb') as f:
				request.send_response(200)
				request.send_header("content-type", "text/html; charset=utf-8")
				return f.read()

		else:
			# this is default handler, when request is not processed by named endpoint - it mostly prints error message
			request.send_response(404)
			request.send_header("content-type", "text/plain; charset=utf-8")
			data = "Error 404: has no handler for path %s\n" % path_full
			return self.__to_bytes(data)

	# #################################################################################################

	def P_list(self, request, path):
		from ..archivczsk import ArchivCZSK

		if path != '':
			return self.reply_error404(request)

		addons = []
		for a in sorted(ArchivCZSK.get_video_addons(), key=lambda x: (x.get_setting('auto_addon_order'), x.name.lower(),)):
			addons.append({
				'name': a.name,
				'id': a.id
			})

		return self.reply_ok(request, json.dumps(addons), 'text/json')

	# #################################################################################################

	def P_config(self, request, path):
		from ..archivczsk import ArchivCZSK

		if not ArchivCZSK.has_addon(path):
			return self.reply_error500(request)

		ret = []
		for category in ArchivCZSK.get_addon(path).settings.get_configlist_categories(True):
			ret.append({
				'label': category['label'],
				'subentries': category['subentries']()
			})

		return self.reply_ok(request, json.dumps(ret), 'text/json')

	# #################################################################################################

	def P_POST_config(self, request, path):
		from ..archivczsk import ArchivCZSK

		if not ArchivCZSK.has_addon(path):
			return self.reply_error500(request)

		addon = ArchivCZSK.get_addon(path)
		addon.settings.pause_change_notifiers()

		for setting in json.loads(request.read()):
			log.info("[%s] setting %s to %s" % (addon, setting['name'], '****' if setting.get('sensitive') else setting['value']))
			addon.set_setting(setting['name'], setting['value'])

		addon.settings.unpause_change_notifiers()
		return self.reply_ok(request, json.dumps({'status': 'ok'}), 'text/json')

	# #################################################################################################

	def P_config_export(self, request, path):
		from ..archivczsk import ArchivCZSK

		if path != '':
			return self.reply_error404(request)

		def addon_settings_to_export(addon):
			addon_settings = {}
			for category in ArchivCZSK.get_addon(addon.id).settings.get_configlist_categories(True):
				for subentry in category['subentries']():
						if str(subentry['default']) != str(subentry['value']):
							addon_settings[subentry['id']] = subentry['value']
						else:
							addon_settings[subentry['id']] = None

			return addon_settings

		ret = {
			'addons': {},
			'profiles': {}
		}
		for addon in ArchivCZSK.get_video_addons():
			settings = addon_settings_to_export(addon)
			if settings:
				ret['addons'][addon.id] = settings

			if not addon.is_virtual():
				profiles = addon.get_profiles()
				if profiles:
					ret['profiles'][addon.id] = profiles

		return self.reply_ok(request, json.dumps(ret), 'text/json', headers={'Content-Disposition': 'attachment; filename="archivczsk_settings.json"'})

	# #################################################################################################

	def P_POST_config_import(self, request, path):
		from ..archivczsk import ArchivCZSK
		from .addon import VirtualVideoAddon

		if path != '':
			return self.reply_error404(request)

		cfg = json.loads(request.read())

		# firstly initialise addon profiles, because some settings can be profile specific and they need to be created before applying settings
		for addon_id, profile_data in cfg.get('profiles', {}).items():
			if ArchivCZSK.has_addon(addon_id):
				addon = ArchivCZSK.get_addon(addon_id)
				addon.set_profiles(profile_data)

				for profile_id, profile_name in profile_data.items():
					virtual_id = VirtualVideoAddon.create_virtual_id(addon_id, profile_id)
					if not ArchivCZSK.has_addon(virtual_id):
						log.debug("Creating profile %s for addon %s" % (profile_id, addon_id))
						addon.repository.add_virtual_addon(addon, profile_id, profile_name)

		ret = {'addons': {}}
		for addon_id, addon_settings in cfg.get('addons', {}).items():
			if ArchivCZSK.has_addon(addon_id):
				addon = ArchivCZSK.get_addon(addon_id)
				ret['addons'][addon.id] = 'ok'

				addon.settings.pause_change_notifiers()

				for setting_name, setting_value in addon_settings.items():
					if setting_value == None:
						# if setting value is null, then reset it to default value
						if addon.settings.set_to_default(setting_name):
							log.info("[%s] resetting config option %s to default value" % (addon, setting_name))

					elif addon.get_setting(setting_name) != setting_value:
						log.info("[%s] setting config option %s to %s" % (addon, setting_name, setting_value))
						addon.set_setting(setting_name, setting_value)

					else:
						log.debug("[%s] config option %s already has value %s, skipping" % (addon, setting_name, setting_value))

				addon.settings.unpause_change_notifiers()
			else:
				ret['addons'][addon_id] = 'not found'

		return self.reply_ok(request, json.dumps(ret), 'text/json')

# #################################################################################################

class ArchivCZSKLogHandler(object):
	METHODS=['GET', 'POST']

	def __to_bytes(self, data):
		if isinstance(data, unicode):
			return data.encode('utf-8')

		return data

	# #################################################################################################

	def reply_error500(self, request):
		request.send_response(500)
		request.send_header("content-type", "text/html")
		data = "<html><head><title>archivCZSK</title></head><body><h1>Error 500: settings failed</h1><br />Internal server error</body></html>"
		return self.__to_bytes(data)

	# #################################################################################################

	def reply_ok(self, request, data, content_type=None, raw=False, headers={}):
		request.send_response(200)
		if content_type:
			request.send_header("content-type", content_type )

		for key, value in headers.items():
			request.send_header(key, value)

		if raw:
			return data
		else:
			return self.__to_bytes(data)

	# #################################################################################################

	def get_relative_path(self, request ):
		return request.path[len(request.path.split('/',2)[1])+2:]

	# #################################################################################################

	def render(self, request):
		path_full = self.get_relative_path( request )
		path = path_full.split('/')[0]
		method = request.command.upper()
		method = '{}_'.format(method) if method != 'GET' else ''

		if len(path):
			func = getattr(self, "P_{}{}".format(method, path), None)

			if callable(func):
				try:
					return self.__to_bytes((func(request, path_full[len(path)+1:])))
				except:
					log.error("Error by handling HTTP request for path %s:\n%s" % (path_full, traceback.format_exc()))
					return self.reply_error500(request)

		return self.__to_bytes(self.default_handler( request, path_full ))

	# #################################################################################################

	def P_get(self, request, path, download=False, zipped=False):
		if path != '':
			return self.reply_error404(request)

		request.send_response(200)
		request.send_header("content-type", "application/zip" if zipped else "text/plain; charset=utf-8")

		if download:
			request.send_header('Content-Disposition', 'attachment; filename="archivCZSK.%s"' % ('zip' if zipped else 'log'))

		data = log.dump_merged_bytes()
		if zipped:
			import zipfile, io
			buf = io.BytesIO()
			with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zip_file:
				zip_file.writestr('archivCZSK.log', data)
			data = buf.getvalue()

		return data

	# #################################################################################################

	def P_download(self, request, path):
		return self.P_get(request, path, download=True)

	# #################################################################################################

	def P_download_zip(self, request, path):
		return self.P_get(request, path, download=True, zipped=True)

	# #################################################################################################

	def P_status(self, request, path):
		if path != '':
			return self.reply_error404(request)

		return self.reply_ok(request, json.dumps({'status': {'1': 'info', '2': 'debug'}.get(config.plugins.archivCZSK.debugMode.value) }), 'text/json')

	# #################################################################################################

	def P_POST_status(self, request, path):
		if path != '':
			return self.reply_error404(request)

		new_status = json.loads(request.read()).get('status')
		if new_status in ('debug', 'info'):
			config.plugins.archivCZSK.debugMode.value = {'info': '1', 'debug': '2'}.get(new_status)
			config.plugins.archivCZSK.debugMode.save()

		return self.P_status(request, path)

	# #################################################################################################

	def default_handler(self, request, path_full ):
		if path_full == '' and request.command.upper() == 'GET':
			with open(os.path.join(HTML_PATH, 'log.html'), 'rb') as f:
				request.send_response(200)
				request.send_header("content-type", "text/html; charset=utf-8")
				return f.read()

		else:
			# this is default handler, when request is not processed by named endpoint - it mostly prints error message
			request.send_response(404)
			request.send_header("content-type", "text/plain; charset=utf-8")
			data = "Error 404: has no handler for path %s\n" % path_full
			return self.__to_bytes(data)

	# #################################################################################################

class ArchivCZSKFallbackHandler(object):
	def render(self, request):
		if request.path == '/':
			request.send_response(302)
			request.send_header("Location", '/addons')
			request.send_header("content-type", "text/plain")
		else:
			request.send_error( 404 )

		return None

# #################################################################################################

class Handler(BaseHTTPRequestHandler):
	protocol_version = 'HTTP/1.1'
	timeout = 12

	# #################################################################################################

	def __init__(self, *args, **kwargs):
		set_thread_name('ArchivCZSK-htcli')
		BaseHTTPRequestHandler.__init__(self, *args, **kwargs)
		self.__eoh_called = False
		self.rtime = 0

	# #################################################################################################

	def do_GET_POST(self):
		request_start = time.time()
		self.__eoh_called = False
		resource = self.path.split('/')[1]

		handler = self.server.root.get(resource, self.server.fallback)
		if handler is not None and self.command.upper() in getattr(handler, 'METHODS', ['GET']):
			try:
				body = handler.render(self)
			except:
				log.error(traceback.format_exc())
				self.send_error(500)
				return

			body_len = len(body) if body else 0
			if not self.__eoh_called:
				self.send_header('Content-Length', body_len)
				self.end_headers()

				if body:
					self.wfile.write(body)
			else:
				self.write(body)
				self.wfile.write(b'0\r\n\r\n')

		else:
			self.send_error( 404 )

		if self.server.developer_mode:
			rtime = (time.time() - request_start) * 1000
			log.debug("Request %s took %dms" % (self.path, int(rtime)))

	# #################################################################################################

	def do_GET(self):
		return self.do_GET_POST()

	# #################################################################################################

	def do_POST(self):
		return self.do_GET_POST()

	# #################################################################################################

	def read(self, size=None):
		if not size:
			size = self.get_header('Content-Length')
			if size == None:
				raise Exception("No body content length received")
			size = int(size)

		return self.rfile.read(size)

	# #################################################################################################

	def write(self, data):
		if not self.__eoh_called:
			self.send_header('Transfer-Encoding', 'chunked')
			self.end_headers()
			self.__eoh_called = True

		if data:
			self.wfile.write('{:X}\r\n'.format(len(data)).encode('ascii'))
			self.wfile.write(data)
			self.wfile.write(b'\r\n')
			self.wfile.flush()

	# #################################################################################################

	def get_header(self, name, default_value=None):
		name = name.lower()
		for k, v in filter(lambda x: x[0].lower() == name, self.headers.items()):
			return v
		return default_value

	# #################################################################################################

	def log_request(self, *args, **kwargs):
		return

	# #################################################################################################

	def log_error(self, format, *args):
		log.debug('HTTP request error: ' + format, *args)

	# #################################################################################################

	def log_message(self, format, *args):
		return

# #################################################################################################

class ArchivCZSKHttpServer(object):
	__instance = None

	@staticmethod
	def start():
		if ArchivCZSKHttpServer.__instance == None:
			log.debug("Starting HTTP server")
			ArchivCZSKHttpServer.__instance = ArchivCZSKHttpServer()
			ArchivCZSKHttpServer.__instance.start_listening()
			global archivCZSKHttpServer
			archivCZSKHttpServer = ArchivCZSKHttpServer.__instance

	@staticmethod
	def stop(stop_cbk=None):
		if ArchivCZSKHttpServer.__instance != None:
			log.debug("Stopping HTTP server")
			ArchivCZSKHttpServer.__instance.stop_listening()
			ArchivCZSKHttpServer.__instance = None
			global archivCZSKHttpServer
			archivCZSKHttpServer = None

			if stop_cbk:
				stop_cbk()

	@staticmethod
	def get_instance():
		return ArchivCZSKHttpServer.__instance

	# #################################################################################################

	def __init__(self):
		self.root = {}
		self.listen_address, self.port = self.get_address_and_port()
		self.running = None
		self.stopping = False
		self.server = None
		self.root['update'] = ArchivCZSKUpdateHandler()
		self.root['addons'] = ArchivCZSKAddonsSettingsHandler()
		self.root['log'] = ArchivCZSKLogHandler()
		self.fallback = ArchivCZSKFallbackHandler()

		if ArchivCZSKLicense.get_instance().check_level(ArchivCZSKLicense.LEVEL_DEVELOPER):
			log.info("Adding RELOAD endpoint to HTTP server")
			self.root['reload'] = ArchivCZSKReloadHandler()
			self.root['e2reload'] = ArchivCZSKE2ReloadHandler()

	# #################################################################################################

	def get_address_and_port(self):
		if config.plugins.archivCZSK.httpLocalhost.value:
			listen_address = '127.0.0.1'
		else:
			listen_address = '0.0.0.0'

		return listen_address, config.plugins.archivCZSK.httpPort.value

	# #################################################################################################

	def start_listening(self, only_restart=False):
		was_started = self.running != None

		listen_address, port = self.get_address_and_port()

		if self.running:
			if only_restart and (listen_address != self.listen_address or port != self.port):
				self.stop_listening()
			else:
				log.info("Restart of HTTP server is not needed")
				return

		self.port = port
		self.listen_address = listen_address

		if only_restart and not was_started:
			# restart requiered, but server is not running - do nothing
			return

		if self.running == None:
			log.info("Starting HTTP server on %s:%s" % (self.listen_address, self.port))
			try:
				self.running = threading.Thread(target=self.httpd_run,args=(self.listen_address,))
				self.running.start()
			except:
				log.error("Failed to start internal HTTP server:\n%s" % traceback.format_exc())

	# #################################################################################################

	def httpd_run(self, listen_address):
		try:
			set_thread_name('ArchivCZSK-httpd')
			self.server = ThreadedHTTPServer( self.root, self.fallback, (listen_address, self.port), Handler)
			log.debug("HTTP Accept thread started")
		except:
			log.error("FATAL: Failed to start HTTP server\n:%s" % traceback.format_exc())
		else:
			self.server.serve_forever(2)

	# #################################################################################################

	def stop_listening(self):
		if self.stopping:
			log.info("HTTP server already in stopping phase")
			return

		if self.running != None:
			self.stopping = True

			if not self.server:
				log.error("FATAL: HTTP server accept thread was started, but server itself is not running")
			else:
				self.server.shutdown()
				self.server.server_close()

			self.running.join()
			self.running = None
			self.stopping = False

	# #################################################################################################

	def getAddonEndpoint(self, handler_or_id, base_url=None, relative=False):
		if isinstance( handler_or_id, AddonHttpRequestHandler ):
			endpoint = handler_or_id.name
		else:
			endpoint = AddonHttpRequestHandler.addonIdToEndpoint(handler_or_id)

		if relative:
			return "/%s" % endpoint
		else:
			if not base_url:
				base_url = '127.0.0.1'

			return "http://%s:%d/%s" % (base_url, self.port, endpoint)

	# #################################################################################################

	def registerRequestHandler(self, requestHandler ):
		self.start_listening()
		log.logInfo( "Adding HTTP request handler for endpoint: %s" % requestHandler.name)
		self.root[requestHandler.name] = requestHandler

	# #################################################################################################

	def unregisterRequestHandler(self, requestHandler ):
		try:
			del self.root[requestHandler.name]
			log.info( "HTTP request handler for endpoint %s removed" % requestHandler.name)
		except:
			log.debug( "HTTP request handler for endpoint %s not found" % requestHandler.name)

	# #################################################################################################

	def getAddonByEndpoint(self, endpoint):
		handler = self.root.get(endpoint)
		return handler.addon if handler else None

	# #################################################################################################

	def urlToEndpoint(self, url):
		server_url = "http://127.0.0.1:%d/" % self.port

		if url.startswith(server_url):
			return url[len(server_url):].split('/')[0]

		return None

# #################################################################################################

archivCZSKHttpServer = None

try:
	if config.plugins.archivCZSK.openwebif_shortcut.value and not config.plugins.archivCZSK.httpLocalhost.value:
		from Plugins.Extensions.WebInterface.WebChilds.Toplevel import addExternalChild
		from twisted.web import resource, server

		log.info("Adding ArchivCZSK shortcut into OpenWebIf")

		class ArchivCZSKRedirect(resource.Resource):
			def render(self, request):
				url = "http://%s:%s/" % (request.getRequestHostname(), config.plugins.archivCZSK.httpPort.value)
				request.redirect(url.encode('utf-8'))
				request.setHeader("Content-Type", "text/plain")
				request.finish()
				return server.NOT_DONE_YET

		addExternalChild(("archivczsk", ArchivCZSKRedirect(), "ArchivCZSK", 1, True))

except:
	log.error(traceback.format_exc())

# #################################################################################################
