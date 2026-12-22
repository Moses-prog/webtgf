import os
import json
import time
import uuid
import datetime
import requests
from flask import Flask, request, render_template_string, redirect, session, url_for, jsonify, Response
from werkzeug.utils import secure_filename
from dotenv import load_dotenv, set_key
load_dotenv()

app = Flask(__name__)
app.secret_key = "super_secret_key_for_session"
ENV_FILE = '.env'
JSON_FILE = 'replacements.json'
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Bot Manager Dashboard</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0/css/all.min.css" rel="stylesheet">
    <style>
        body { 
            background-color: #d1d5db; /* Light grey matching inspiration */
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; 
        }
        .neumorphic {
            background: #e5e7eb;
            box-shadow: 8px 8px 16px #c3c4c7, -8px -8px 16px #ffffff;
        }
        .neumorphic-inset {
            background: #e5e7eb;
            box-shadow: inset 4px 4px 8px #c3c4c7, inset -4px -4px 8px #ffffff;
        }
        .neumorphic-card {
            background: #e5e7eb;
            border-radius: 20px;
            box-shadow: 5px 5px 15px #c8cacd, -5px -5px 15px #ffffff;
        }
        .floating-sidebar {
            background: #2a2a2a;
            border-radius: 20px;
            box-shadow: 10px 10px 20px rgba(0,0,0,0.2);
        }
        /* Custom Scrollbar */
        ::-webkit-scrollbar { width: 8px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: #b0b0b0; border-radius: 4px; }
    </style>
</head>
<body class="h-screen flex flex-col md:flex-row antialiased text-gray-800 bg-[#d1d5db]">

    {% if not session.get('logged_in') %}
    <!-- LOGIN SCREEN -->
    <div class="m-auto neumorphic-card p-6 md:p-10 w-full max-w-md text-center mx-4 md:mx-auto">
        <div class="mb-6">
            <i class="fa-solid fa-fingerprint text-4xl text-gray-600 mb-2"></i>
            <h2 class="text-2xl font-bold text-gray-800">System Login</h2>
            <p class="text-sm text-gray-500 mt-2">Log in as Admin or Tenant.</p>
        </div>
        <form method="POST" action="/login" class="space-y-4">
            <div class="text-left">
                <label class="block text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1">Select Role</label>
                <select name="role" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700">
                    <option value="tenant">Tenant (Manage Rules)</option>
                    <option value="admin">Admin (System Config)</option>
                </select>
            </div>
            <div class="text-left">
                <label class="block text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1">Password</label>
                <input type="password" name="password" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700" placeholder="Type anything for now...">
            </div>
            <button type="submit" class="w-full bg-gray-800 text-white font-bold py-3 rounded-xl shadow-lg hover:bg-gray-700 transition">Enter Dashboard</button>
        </form>
    </div>
    
    {% else %}
    <!-- DASHBOARD LAYOUT -->
    
    <!-- Mobile Header / Navbar -->
    <div class="md:hidden flex items-center justify-between p-4 neumorphic mb-4 shadow-sm z-20">
        <div class="flex items-center space-x-2">
            <i class="fa-solid fa-robot text-blue-500 text-xl"></i>
            <span class="font-bold text-gray-800">WP Relay</span>
        </div>
        <div class="flex space-x-4">
            <a href="/?tab=dashboard" class="{% if tab == 'dashboard' %}text-blue-600{% else %}text-gray-500{% endif %}"><i class="fa-solid fa-wand-magic-sparkles text-xl"></i></a>
            <a href="/?tab=help" class="{% if tab == 'help' %}text-blue-600{% else %}text-gray-500{% endif %}"><i class="fa-solid fa-circle-info text-xl"></i></a>
            {% if session.get('role') == 'admin' %}
            <a href="/?tab=admin" class="{% if tab == 'admin' %}text-blue-600{% else %}text-gray-500{% endif %}"><i class="fa-solid fa-server text-xl"></i></a>
            {% endif %}
            <a href="/logout" class="text-red-400"><i class="fa-solid fa-arrow-right-from-bracket text-xl"></i></a>
        </div>
    </div>
    
    <!-- Desktop Far Left Dark Sidebar -->
    <nav class="hidden md:flex w-16 floating-sidebar flex-col items-center py-8 space-y-8 z-20 text-gray-400 m-4 lg:m-8 mr-0">
        <a href="#" class="text-white bg-gray-700 p-3 rounded-xl shadow-inner"><i class="fa-solid fa-robot"></i></a>
        <a href="/?tab=dashboard" class="{% if tab == 'dashboard' %}text-white{% else %}hover:text-white{% endif %} transition"><i class="fa-solid fa-wand-magic-sparkles"></i></a>
        <a href="/?tab=help" class="{% if tab == 'help' %}text-white{% else %}hover:text-white{% endif %} transition"><i class="fa-solid fa-circle-question"></i></a>
        {% if session.get('role') == 'admin' %}
        <a href="/?tab=admin" class="{% if tab == 'admin' %}text-white{% else %}hover:text-white{% endif %} transition"><i class="fa-solid fa-server"></i></a>
        {% endif %}
        <div class="flex-1"></div>
        <a href="/logout" class="hover:text-red-400 transition" title="Logout"><i class="fa-solid fa-arrow-right-from-bracket"></i></a>
    </nav>
    
    <!-- Desktop Secondary Light Sidebar -->
    <aside class="hidden md:flex w-64 neumorphic rounded-l-3xl -ml-4 pl-8 pr-4 py-8 z-10 flex-col my-4 lg:my-8">
        <!-- Profile -->
        <div class="flex items-center space-x-3 mb-10 pl-2">
            <div class="w-10 h-10 rounded-full bg-gray-300 flex items-center justify-center shadow-inner overflow-hidden">
                <i class="fa-solid fa-user text-gray-500"></i>
            </div>
            <div>
                <h3 class="text-sm font-bold text-gray-800">{{ session.get('role').capitalize() }} User</h3>
                <p class="text-xs text-gray-500">Active Workspace</p>
            </div>
        </div>

        <h4 class="text-xs font-bold text-gray-400 uppercase tracking-wider mb-3">Management</h4>
        <ul class="space-y-1 mb-8">
            <li>
                <a href="/?tab=dashboard" class="flex items-center px-4 py-2 rounded-lg text-sm font-medium {% if tab == 'dashboard' %}bg-white/50 shadow-sm text-gray-900{% else %}text-gray-600 hover:bg-white/30{% endif %}">
                    <i class="fa-solid fa-wand-magic-sparkles w-6"></i> My Bot Rules
                </a>
            </li>
            <li>
                <a href="/?tab=help" class="flex items-center px-4 py-2 rounded-lg text-sm font-medium {% if tab == 'help' %}bg-white/50 shadow-sm text-gray-900{% else %}text-gray-600 hover:bg-white/30{% endif %}">
                    <i class="fa-solid fa-book w-6"></i> Instructions
                </a>
            </li>
            {% if session.get('role') == 'admin' %}
            <li>
                <a href="/?tab=admin" class="flex items-center px-4 py-2 rounded-lg text-sm font-medium {% if tab == 'admin' %}bg-white/50 shadow-sm text-gray-900{% else %}text-gray-600 hover:bg-white/30{% endif %}">
                    <i class="fa-solid fa-server w-6"></i> System Settings
                </a>
            </li>
            {% endif %}
        </ul>
        
        <div class="flex-1"></div>
        <h4 class="text-xs font-bold text-gray-400 uppercase tracking-wider mb-3">System Status</h4>
        <div class="neumorphic-inset p-4 rounded-xl">
            {% if is_online %}
            <div class="flex items-center mb-2">
                <span class="w-3 h-3 rounded-full bg-green-500 mr-3 animate-pulse shadow-[0_0_8px_#22c55e]"></span> 
                <span class="text-sm font-bold text-gray-800">Bot Online</span>
            </div>
            <p class="text-xs text-gray-500">Actively listening for messages in background.</p>
            {% else %}
            <div class="flex items-center mb-2">
                <span class="w-3 h-3 rounded-full bg-red-500 mr-3 shadow-[0_0_8px_#ef4444]"></span> 
                <span class="text-sm font-bold text-gray-800">Bot Offline</span>
            </div>
            <p class="text-xs text-gray-500">The python forwarder script is not running.</p>
            {% endif %}
        </div>
    </aside>

    <!-- Main Content Area -->
    <main class="flex-1 neumorphic md:rounded-r-3xl rounded-none p-4 md:p-8 lg:p-12 overflow-y-auto z-10 border-l border-white/20 md:my-4 lg:my-8 mb-0 pb-12 relative">
        
        <!-- Mobile Status Indicator -->
        <div class="md:hidden absolute top-4 right-4 flex items-center bg-white/50 px-3 py-1 rounded-full shadow-sm">
            {% if is_online %}
            <span class="w-2 h-2 rounded-full bg-green-500 mr-2 animate-pulse"></span> <span class="text-xs font-bold">Online</span>
            {% else %}
            <span class="w-2 h-2 rounded-full bg-red-500 mr-2"></span> <span class="text-xs font-bold">Offline</span>
            {% endif %}
        </div>

        {% if tab == 'help' %}
        <!-- INSTRUCTIONS -->
        <div class="max-w-4xl mx-auto md:mx-0">
            <h1 class="text-2xl md:text-3xl font-light text-gray-800 mb-2">How to use this System</h1>
            <p class="text-gray-500 mb-8 text-sm md:text-base">A quick guide for non-technical users.</p>
            
            <div class="space-y-6">
                <div class="neumorphic-card p-6 md:p-8">
                    <h3 class="text-lg font-bold text-blue-600 mb-2"><i class="fa-solid fa-tower-broadcast mr-2"></i> How Channels Work</h3>
                    <p class="text-sm text-gray-700 leading-relaxed">
                        In the <b>Bot Rules</b> tab, you will see <i>Sources</i> and <i>Targets</i>. <br><br>
                        <b>Sources:</b> These are the channels the bot watches. When a new message is posted here, the bot grabs it immediately. Type them like <code>@crypto_news</code>.<br>
                        <b>Targets:</b> This is where the bot sends the final message after applying your rules. Usually your own channel, like <code>@my_crypto_channel</code>.
                    </p>
                </div>
                
                <div class="neumorphic-card p-6 md:p-8">
                    <h3 class="text-lg font-bold text-purple-600 mb-2"><i class="fa-solid fa-wand-magic-sparkles mr-2"></i> Links &amp; Usernames (No Tech Skills Needed)</h3>
                    <p class="text-sm text-gray-700 leading-relaxed">
                        Save time with automatic link and username swapping:<br><br>
                        - <b>1 link for everything:</b> Paste 1 link in the Default Link box to swap every link in a post.<br>
                        - <b>2 DIFFERENT links in one post?</b> Add <b>Specific Link Rules</b> below (e.g. if old link contains <code>site1.com</code> &rarr; swap to your 1st link; <code>site2.com</code> &rarr; your 2nd link, or leave empty to keep untouched!). Or put 2 links on separate lines in Default Link (Line 1 replaces 1st link, Line 2 replaces 2nd link).<br>
                        - <b>@Usernames:</b> Enter your <code>@username</code> to swap every mention (like <code>@admin</code>) to yours.
                    </p>
                </div>
                
                <div class="neumorphic-card p-6 md:p-8">
                    <h3 class="text-lg font-bold text-indigo-600 mb-2"><i class="fa-solid fa-image mr-2"></i> Image Override</h3>
                    <p class="text-sm text-gray-700 leading-relaxed">
                        If you upload an image in the settings, the bot will <b>replace</b> any incoming picture or video with your uploaded image. <br><br>
                        <i>Note: It will ONLY replace images if the original message actually contained a picture/video. If the original message was just text, it will remain just text!</i>
                    </p>
                </div>
            </div>
        </div>
        
        {% elif tab == 'admin' %}
        <!-- ADMIN SETTINGS -->
        <div class="max-w-4xl mx-auto md:mx-0 space-y-8">
            <h1 class="text-2xl md:text-3xl font-light text-gray-800 mb-2">WP Relay Control Center</h1>
            <p class="text-gray-500 mb-8 text-sm md:text-base">Admin only. Manage your platform, tenants, and view analytics.</p>
            
            <!-- Analytics -->
            <div class="neumorphic-card p-4 md:p-8">
                <h2 class="text-lg font-bold text-gray-800 mb-4 border-b border-gray-300/50 pb-2"><i class="fa-solid fa-chart-line mr-2"></i> Analytics</h2>
                <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
                    <div class="neumorphic-inset p-6 rounded-xl text-center">
                        <p class="text-sm text-gray-500 uppercase font-bold tracking-wider mb-2">Total Tenants</p>
                        <p class="text-3xl font-light text-gray-800">{{ tenants|length }}</p>
                    </div>
                    <div class="neumorphic-inset p-6 rounded-xl text-center">
                        <p class="text-sm text-gray-500 uppercase font-bold tracking-wider mb-2">Total Forwards</p>
                        <p class="text-3xl font-light text-gray-800">{{ stats.total }}</p>
                    </div>
                    <div class="neumorphic-inset p-6 rounded-xl text-center">
                        <p class="text-sm text-gray-500 uppercase font-bold tracking-wider mb-2">Today's Activity</p>
                        <p class="text-3xl font-light text-gray-800">{{ stats.today }}</p>
                    </div>
                </div>
            </div>

            <!-- Tenant Management -->
            <div class="neumorphic-card p-4 md:p-8">
                <h2 class="text-lg font-bold text-gray-800 mb-4 border-b border-gray-300/50 pb-2"><i class="fa-solid fa-users mr-2"></i> Tenant Management</h2>
                
                <div class="mb-6">
                    <h3 class="text-sm font-bold text-gray-600 mb-3">Active Tenants:</h3>
                    <div class="flex flex-wrap gap-2">
                        {% for t in tenants %}
                        <span class="bg-blue-100 text-blue-800 text-xs font-semibold px-3 py-1 rounded-full border border-blue-200">{{ t }}</span>
                        {% else %}
                        <span class="text-sm text-gray-400">No active tenants.</span>
                        {% endfor %}
                    </div>
                </div>

                <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <form method="POST" action="/add_tenant" class="neumorphic-inset p-4 rounded-xl space-y-4">
                        <label class="block text-xs font-bold text-gray-500 uppercase">Add Tenant ID</label>
                        <input type="text" name="tenant_id" placeholder="Telegram Chat ID" class="w-full bg-white/50 px-4 py-2 rounded-lg outline-none text-gray-700 text-sm">
                        <button type="submit" class="w-full bg-blue-600 text-white px-4 py-2 rounded-lg font-bold shadow hover:bg-blue-700 transition text-sm"><i class="fa-solid fa-plus mr-1"></i> Add</button>
                    </form>
                    <form method="POST" action="/remove_tenant" class="neumorphic-inset p-4 rounded-xl space-y-4">
                        <label class="block text-xs font-bold text-gray-500 uppercase">Remove Tenant ID</label>
                        <input type="text" name="tenant_id" placeholder="Telegram Chat ID" class="w-full bg-white/50 px-4 py-2 rounded-lg outline-none text-gray-700 text-sm">
                        <button type="submit" class="w-full bg-red-500 text-white px-4 py-2 rounded-lg font-bold shadow hover:bg-red-600 transition text-sm"><i class="fa-solid fa-trash mr-1"></i> Remove</button>
                    </form>
                </div>
            </div>

            <!-- AI Broadcast Center -->
            <div class="neumorphic-card p-4 md:p-8 space-y-6">
                <div class="flex flex-col md:flex-row md:items-center justify-between border-b border-gray-300/50 pb-3 gap-2">
                    <div>
                        <h2 class="text-lg font-bold text-gray-800"><i class="fa-solid fa-bullhorn mr-2"></i> AI Broadcast Center</h2>
                        <p class="text-xs text-gray-500">Generate targeted announcements with Google Gemini and broadcast to specific tenants or all users.</p>
                    </div>
                    <span class="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-blue-100 text-blue-800 border border-blue-200">
                        Google Gemini AI
                    </span>
                </div>

                <!-- 1. Select Recipients -->
                <div>
                    <label class="block text-xs font-bold text-gray-600 uppercase tracking-wider mb-2">1. Select Target Recipients</label>
                    <div class="flex flex-wrap gap-2 mb-3">
                        <button type="button" onclick="selectThreeDisconnectedTenants()" class="text-xs bg-amber-100 hover:bg-amber-200 text-amber-900 border border-amber-300 font-bold px-3 py-1.5 rounded-lg transition">
                            Target 3 Disconnected Tenants (7531221514, 7600806544, 8094046191)
                        </button>
                        <button type="button" onclick="selectAllTenants(true)" class="text-xs bg-gray-200 hover:bg-gray-300 text-gray-700 font-semibold px-3 py-1.5 rounded-lg transition">
                            Select All
                        </button>
                        <button type="button" onclick="selectAllTenants(false)" class="text-xs bg-gray-200 hover:bg-gray-300 text-gray-700 font-semibold px-3 py-1.5 rounded-lg transition">
                            Clear All
                        </button>
                    </div>
                    
                    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 p-3 neumorphic-inset rounded-xl max-h-48 overflow-y-auto" id="tenantCheckboxList">
                        {% for t in tenants %}
                        <label class="flex items-center space-x-2 p-2 rounded-lg hover:bg-white/40 cursor-pointer text-xs text-gray-700">
                            <input type="checkbox" name="broadcast_recipient" value="{{ t }}" class="rounded text-blue-600 focus:ring-blue-500 h-4 w-4" {% if t in ['7531221514', '7600806544', '8094046191'] %}checked{% endif %}>
                            <span class="font-mono font-medium">{{ t }}</span>
                            {% if t == '7531221514' %}<span class="text-gray-500 truncate">(@mrunknown75755)</span>{% endif %}
                            {% if t == '7600806544' %}<span class="text-gray-500 truncate">(@Coachdora1)</span>{% endif %}
                            {% if t == '8094046191' %}<span class="text-gray-500 truncate">(@Taskafriksupport1)</span>{% endif %}
                        </label>
                        {% endfor %}
                    </div>
                </div>

                <!-- 2. AI Generator Prompt -->
                <div class="space-y-4">
                    <div>
                        <label class="block text-xs font-bold text-gray-600 uppercase tracking-wider mb-2">2. AI Announcement Generator</label>
                        <div class="flex flex-col sm:flex-row gap-2 mb-3">
                            <button type="button" id="btn-quick-reconnect-ai" onclick="generateBroadcastAi('reconnect')" class="bg-blue-600 hover:bg-blue-700 text-white font-bold text-xs px-4 py-2.5 rounded-xl shadow transition flex items-center justify-center">
                                <i class="fa-solid fa-wand-magic-sparkles mr-2"></i> 1-Click Generate Reconnect Alert
                            </button>
                        </div>
                        <div class="flex flex-col sm:flex-row gap-2">
                            <input type="text" id="inp-admin-custom-ai-prompt" placeholder="Or enter custom instructions (e.g. explain server upgrade and ask them to test)..." class="flex-1 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-xs text-gray-700">
                            <button type="button" id="btn-custom-ai-gen" onclick="generateBroadcastAi('custom')" class="bg-gray-800 hover:bg-gray-700 text-white font-bold text-xs px-4 py-2.5 rounded-xl shadow transition">
                                Generate Custom
                            </button>
                        </div>
                    </div>

                    <!-- Promote Another Bot -->
                    <div class="p-4 neumorphic-inset rounded-xl space-y-3">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <span class="text-xs font-bold text-gray-700 uppercase tracking-wider"><i class="fa-solid fa-robot mr-1 text-indigo-600"></i> Promote Another Bot</span>
                            <button type="button" onclick="fillWpStudioPromoPreset()" class="text-[11px] bg-indigo-100 hover:bg-indigo-200 text-indigo-800 font-bold px-2.5 py-1 rounded-lg transition">Use WP Studio Preset</button>
                        </div>
                        <div class="grid grid-cols-1 md:grid-cols-2 gap-2">
                            <input type="text" id="inp-web-promo-bot-name" placeholder="Bot Name (e.g. WP Studio)" class="neumorphic-inset px-3 py-2 rounded-lg outline-none text-xs text-gray-700 bg-white/50">
                            <input type="text" id="inp-web-promo-bot-handle" placeholder="@AnotherBot or https://t.me/..." class="neumorphic-inset px-3 py-2 rounded-lg outline-none text-xs text-gray-700 bg-white/50">
                        </div>
                        <div class="flex flex-col sm:flex-row gap-2">
                            <input type="text" id="inp-web-promo-bot-pitch" placeholder="What does this bot do? (short pitch for users)..." class="flex-1 neumorphic-inset px-3 py-2 rounded-lg outline-none text-xs text-gray-700 bg-white/50">
                            <button type="button" id="btn-web-promo-ai" onclick="generateBroadcastAi('promote_bot')" class="bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-xs px-4 py-2 rounded-lg shadow transition">
                                Generate Bot Promo
                            </button>
                        </div>
                    </div>
                </div>

                <!-- 3. Message Preview & Editing -->
                <div>
                    <label class="block text-xs font-bold text-gray-600 uppercase tracking-wider mb-2">3. Message Text (HTML Supported)</label>
                    <textarea id="inp-broadcast-message" rows="6" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-800 font-mono text-xs" placeholder="Message to broadcast to selected recipients..."></textarea>
                </div>

                <!-- 4. Optional Promotional Image -->
                <div class="p-4 neumorphic-inset rounded-xl space-y-2">
                    <div class="flex items-center justify-between gap-2">
                        <label class="block text-xs font-bold text-gray-600 uppercase tracking-wider">4. Promotional Image (Optional)</label>
                        <button type="button" id="btn-clear-web-broadcast-img" onclick="clearWebBroadcastImage()" class="hidden text-[11px] text-red-600 font-semibold hover:underline">Remove Image</button>
                    </div>
                    <div class="grid grid-cols-1 md:grid-cols-2 gap-3 items-center">
                        <input type="file" id="inp-broadcast-image-file" accept="image/*" onchange="previewWebBroadcastImage(this)" class="text-xs text-gray-700 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-gray-800 file:text-white hover:file:bg-gray-700">
                        <input type="text" id="inp-broadcast-image-url" placeholder="Or paste direct https image URL (optional)..." class="w-full neumorphic-inset px-3 py-2 rounded-lg outline-none text-xs text-gray-700 bg-white/50">
                    </div>
                    <img id="web-broadcast-img-preview" class="hidden max-h-40 rounded-lg border border-gray-300 mt-2" alt="Broadcast image preview">
                </div>

                <!-- 5. Bot Inline Button (Opens bot directly, no link shown in text) -->
                <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                        <label class="block text-xs font-bold text-gray-600 uppercase tracking-wider mb-1">Bot Button Label (Optional)</label>
                        <input type="text" id="inp-broadcast-btn-text" value="Reconnect Telegram" placeholder="Button Label (e.g. Open WP Studio)" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-xs text-gray-700">
                    </div>
                    <div>
                        <label class="block text-xs font-bold text-gray-600 uppercase tracking-wider mb-1">Target Bot URL / @Handle (Attached to Button)</label>
                        <input type="text" id="inp-broadcast-btn-url" value="https://t.me/wprelaybot" placeholder="https://t.me/wpstudiobot or @wpstudiobot" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-xs text-gray-700">
                    </div>
                </div>

                <!-- Send Button & Status -->
                <div class="pt-4 border-t border-gray-300/50 flex flex-col sm:flex-row items-center justify-between gap-4">
                    <div class="flex flex-wrap gap-2 w-full sm:w-auto">
                        <button type="button" id="btn-preview-admin-broadcast" onclick="sendAdminBroadcastFromWeb(true)" class="w-full sm:w-auto bg-blue-600 hover:bg-blue-700 text-white font-bold px-5 py-3 rounded-xl shadow transition text-sm">
                            <i class="fa-solid fa-eye mr-2"></i> Test Preview to Me
                        </button>
                        <button type="button" id="btn-send-admin-broadcast" onclick="sendAdminBroadcastFromWeb(false)" class="w-full sm:w-auto bg-green-600 hover:bg-green-700 text-white font-bold px-8 py-3 rounded-xl shadow transition text-sm">
                            <i class="fa-solid fa-paper-plane mr-2"></i> Send Broadcast
                        </button>
                    </div>
                    <div id="broadcast-status-badge" class="text-xs text-gray-600 font-medium hidden"></div>
                </div>
            </div>

            <!-- API Config -->
            <form method="POST" action="/update_admin" class="neumorphic-card p-4 md:p-8 space-y-6">
                <h2 class="text-lg font-bold text-gray-800 mb-4 border-b border-gray-300/50 pb-2"><i class="fa-solid fa-key mr-2"></i> Admin's API Config</h2>
                <div>
                    <label class="block text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">Telegram API ID</label>
                    <input type="text" name="api_id" value="{{ env_data.get('API_ID', '') }}" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 font-mono text-sm">
                </div>
                <div>
                    <label class="block text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">Telegram API Hash</label>
                    <input type="password" name="api_hash" value="{{ env_data.get('API_HASH', '') }}" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 font-mono text-sm">
                </div>
                <div>
                    <label class="block text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">Telegram Session String</label>
                    <textarea name="session_string" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 font-mono h-24 text-xs">{{ env_data.get('SESSION_STRING', '') }}</textarea>
                </div>
                <div class="pt-4 border-t border-gray-300/50">
                    <button type="submit" class="w-full md:w-auto bg-gray-800 text-white px-8 py-3 rounded-xl font-bold shadow-md hover:bg-gray-700 transition">Save API Config</button>
                </div>
            </form>
        </div>
        
        {% else %}
        <!-- TENANT DASHBOARD (BOT RULES) -->
        <div class="max-w-5xl mx-auto md:mx-0">
            <h1 class="text-2xl md:text-3xl font-light text-gray-800 mb-2">Bot Rules & Routing</h1>
            <p class="text-gray-500 mb-8 text-sm md:text-base">Easily control what your bot listens to and how it modifies messages.</p>

            <form method="POST" action="/update_tenant" enctype="multipart/form-data" class="space-y-6 md:space-y-8">
                
                <!-- 1. CHANNELS -->
                <div class="neumorphic-card p-5 md:p-8">
                    <h2 class="text-md md:text-lg font-bold text-gray-800 mb-4 border-b border-gray-300/50 pb-2">1. Where should the bot listen and post?</h2>
                    <div class="grid grid-cols-1 md:grid-cols-2 gap-6 md:gap-8">
                        <div>
                            <label class="block text-sm font-semibold text-gray-700 mb-2">Listen to these Channels (Sources)</label>
                            <p class="text-xs text-gray-500 mb-2">Separate multiple channels with commas. (e.g. @news, @crypto)</p>
                            <input type="text" name="sources" value="{{ env_data.get('SOURCE_CHANNELS', '') }}" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm">
                        </div>
                        <div>
                            <label class="block text-sm font-semibold text-gray-700 mb-2">Forward messages to (Targets)</label>
                            <p class="text-xs text-gray-500 mb-2">Separate multiple channels with commas. (e.g. @my_channel, @group2)</p>
                            <input type="text" name="targets" value="{{ env_data.get('TARGET_CHANNELS', '') }}" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm">
                        </div>
                    </div>
                </div>

                <!-- 2. LINKS & MEDIA -->
                <div class="neumorphic-card p-5 md:p-8">
                    <h2 class="text-md md:text-lg font-bold text-gray-800 mb-4 border-b border-gray-300/50 pb-2">2. Links, Multiple Links &amp; Media Swapper</h2>
                    <div class="bg-white/40 border border-indigo-200/70 rounded-xl p-4 mb-5 text-xs text-gray-700 leading-relaxed">
                        <p class="font-bold text-indigo-700 mb-1">Quick Guide: What if a post has 2 different links?</p>
                        <p><b>Easiest way:</b> Add <b>Specific Link Rules</b> just below — tell the bot a word/website from each old link and what to change it to (or leave the new link blank to keep it untouched).<br>
                        <b>Link Order way:</b> Put 2 links on separate lines in <b>Default Link</b> below — Line 1 replaces the 1st link, Line 2 replaces the 2nd link.</p>
                    </div>
                    <div class="grid grid-cols-1 md:grid-cols-2 gap-6 md:gap-8">
                        <div>
                            <label class="block text-sm font-semibold text-gray-700 mb-2">Default Link for Other Links (Optional):</label>
                            <p class="text-xs text-gray-500 mb-2"><b>Leave empty:</b> only Specific Link Rules below change links. <b>Paste 1 link:</b> replaces all other links. <b>Paste 2+ links (one per line):</b> Line 1 changes 1st link, Line 2 changes 2nd link (type <code>KEEP</code> on a line to skip).</p>
                            <textarea name="global_link" rows="3" placeholder="https://my-first-link.com&#10;https://my-second-link.com" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm">{{ json_data.get('replace_all_links_with', '') }}</textarea>
                            <label class="block text-xs font-semibold text-gray-600 mt-3 mb-1">Links to Never Change (Optional, separate with commas):</label>
                            <input type="text" name="exclude_link_keywords" value="{{ json_data.get('exclude_link_keywords', '') }}" placeholder="redbagCode, gift" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm">
                        </div>
                        <div>
                            <label class="block text-sm font-semibold text-gray-700 mb-2">Change All @Usernames To Yours:</label>
                            <p class="text-xs text-gray-500 mb-2">Automatically swaps every <code>@someone</code> mention to your username.</p>
                            <input type="text" name="global_username" value="{{ json_data.get('replace_all_usernames_with', '') }}" placeholder="@myusername" class="w-full neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm">
                        </div>
                    </div>

                    <div class="mt-6 pt-6 border-t border-gray-300/50">
                        <label class="block text-sm font-semibold text-gray-700 mb-1">Specific Link Rules (Best for 2+ Different Links)</label>
                        <p class="text-xs text-gray-500 mb-3">Type a word or website found inside the old link (even <code>t.me/</code>) on the left, and put your new link on the right. Leave the right box blank if you want that old link kept untouched.</p>
                        <div id="link-rules-container" class="space-y-3">
                            {% for lr in json_data.get('link_rules', []) %}
                            <div class="flex flex-col md:flex-row md:items-center space-y-2 md:space-y-0 md:space-x-3 group bg-white/30 p-3 md:p-0 rounded-xl md:bg-transparent">
                                <input type="text" name="link_match[]" value="{{ lr.get('match', '') }}" class="w-full md:w-2/5 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm" placeholder="Old link contains (e.g. site1.com)">
                                <i class="fa-solid fa-arrow-right text-gray-400 text-center hidden md:block"></i>
                                <input type="text" name="link_replace[]" value="{{ lr.get('replace', '') }}" class="w-full md:flex-1 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm" placeholder="Your new link (leave blank to KEEP original)">
                                <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 px-2 text-sm self-end md:self-auto">Remove</button>
                            </div>
                            {% endfor %}
                            <div class="flex flex-col md:flex-row md:items-center space-y-2 md:space-y-0 md:space-x-3 group bg-white/30 p-3 md:p-0 rounded-xl md:bg-transparent">
                                <input type="text" name="link_match[]" class="w-full md:w-2/5 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm" placeholder="Old link contains (e.g. site1.com)">
                                <i class="fa-solid fa-arrow-right text-gray-400 text-center hidden md:block"></i>
                                <input type="text" name="link_replace[]" class="w-full md:flex-1 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm" placeholder="Your new link (leave blank to KEEP original)">
                                <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 px-2 text-sm self-end md:self-auto">Remove</button>
                            </div>
                        </div>
                        <button type="button" onclick="addLinkRuleRow()" class="mt-3 text-xs font-semibold text-gray-600 hover:text-gray-900 bg-white/40 px-4 py-2 rounded-lg shadow-sm">
                            <i class="fa-solid fa-plus mr-1"></i> Add Link Rule
                        </button>
                        <script>
                            function addLinkRuleRow() {
                                const c = document.getElementById('link-rules-container');
                                const row = document.createElement('div');
                                row.className = 'flex flex-col md:flex-row md:items-center space-y-2 md:space-y-0 md:space-x-3 group bg-white/30 p-3 md:p-0 rounded-xl md:bg-transparent';
                                row.innerHTML = `
                                    <input type="text" name="link_match[]" class="w-full md:w-2/5 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm" placeholder="Old link contains (e.g. site2.com)">
                                    <i class="fa-solid fa-arrow-right text-gray-400 text-center hidden md:block"></i>
                                    <input type="text" name="link_replace[]" class="w-full md:flex-1 neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm" placeholder="Your new link (leave blank to KEEP original)">
                                    <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 px-2 text-sm self-end md:self-auto">Remove</button>
                                `;
                                c.appendChild(row);
                            }
                        </script>
                    </div>
                    
                    <div class="mt-6 pt-6 border-t border-gray-300/50">
                        <label class="block text-sm font-semibold text-gray-700 mb-2">Replace Photos/Videos With Custom Image:</label>
                        <p class="text-xs text-gray-500 mb-3">Upload an image to override incoming media, OR paste a URL to an image below.</p>
                        
                        <div class="flex flex-col md:flex-row items-center space-y-3 md:space-y-0 md:space-x-4 mb-3">
                            <input type="file" name="image_upload" accept="image/*" class="w-full md:w-1/2 text-sm text-gray-600 file:mr-4 file:py-2 file:px-4 file:rounded-full file:border-0 file:text-xs file:font-semibold file:bg-white file:text-gray-700 hover:file:bg-gray-100 cursor-pointer neumorphic-inset p-2 rounded-xl">
                            <span class="text-sm text-gray-500 font-bold hidden md:block">OR</span>
                            <input type="text" name="image_url" value="{{ json_data.get('image_swap_url', '') }}" placeholder="Paste Image URL here..." class="w-full md:w-1/2 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm">
                        </div>
                        {% if json_data.get('image_swap_path') or json_data.get('image_swap_url') %}
                        <div class="bg-green-100/50 p-3 rounded-lg border border-green-200 mt-4">
                            <p class="text-xs text-green-700 font-bold"><i class="fa-solid fa-check-circle mr-1"></i> Custom image is currently active.</p>
                            <label class="flex items-center mt-2 text-sm text-gray-700">
                                <input type="checkbox" name="remove_image" class="mr-2 rounded"> Check this box to remove custom image.
                            </label>
                        </div>
                        {% endif %}
                    </div>
                    
                    <div class="pt-6 border-t border-gray-300/50">
                        <label class="block text-sm font-bold text-gray-700 mb-2">Video Override <span class="text-xs font-normal text-gray-500">(PRO)</span></label>
                        <p class="text-xs text-gray-500 mb-3">Upload a video or provide a URL to replace any incoming videos.</p>
                        <div class="flex flex-col md:flex-row gap-4 items-center">
                            <input type="file" name="video_upload" accept="video/*" class="w-full md:w-1/2 text-sm text-gray-600 file:mr-4 file:py-2 file:px-4 file:rounded-full file:border-0 file:text-xs file:font-semibold file:bg-white file:text-gray-700 hover:file:bg-gray-100 cursor-pointer neumorphic-inset p-2 rounded-xl">
                            <span class="text-sm text-gray-500 font-bold hidden md:block">OR</span>
                            <input type="text" name="video_url" value="{{ json_data.get('video_swap_url', '') }}" placeholder="Paste Video URL here..." class="w-full md:w-1/2 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm">
                        </div>
                        {% if json_data.get('video_swap_path') or json_data.get('video_swap_url') %}
                        <div class="bg-indigo-100/50 p-3 rounded-lg border border-indigo-200 mt-4">
                            <p class="text-xs text-indigo-700 font-bold"><i class="fa-solid fa-check-circle mr-1"></i> Custom video is currently active.</p>
                            <label class="flex items-center mt-2 text-sm text-gray-700">
                                <input type="checkbox" name="remove_video" class="mr-2 rounded"> Check this box to remove custom video.
                            </label>
                        </div>
                        {% endif %}
                    </div>

                    <div class="mt-6 pt-6 border-t border-gray-300/50">
                        <input type="hidden" name="signal_section_present" value="1">
                        <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-2">
                            <label class="block text-sm font-bold text-indigo-700"><i class="fa-solid fa-images mr-1"></i> Mines Signal Multi-Image Pool</label>
                            <label class="inline-flex items-center text-xs font-semibold text-gray-700 cursor-pointer">
                                <input type="checkbox" name="signal_image_enabled" class="mr-2 rounded" {% if json_data.get('signal_image_enabled') %}checked{% endif %}>
                                Active on Mines Signals
                            </label>
                        </div>
                        <p class="text-xs text-gray-500 mb-3">Upload multiple Mines grid photos here (up to 30). When a post like <code>10TH SIGNAL ON MINES CASINO</code> / <code>Set Mines</code> / <code>3 Traps</code> arrives, the bot automatically replaces its image with one of yours — leaving normal posts untouched.</p>

                        <div class="grid grid-cols-1 md:grid-cols-2 gap-4 mb-3">
                            <div>
                                <label class="block text-xs font-semibold text-gray-600 mb-1">Upload Multiple Images (Select 1 or Many):</label>
                                <input type="file" name="signal_images_upload[]" multiple accept="image/*" class="w-full text-sm text-gray-600 file:mr-4 file:py-2 file:px-4 file:rounded-full file:border-0 file:text-xs file:font-semibold file:bg-white file:text-gray-700 hover:file:bg-gray-100 cursor-pointer neumorphic-inset p-2 rounded-xl">
                            </div>
                            <div>
                                <label class="block text-xs font-semibold text-gray-600 mb-1">Or Add Image URLs (one per line):</label>
                                <textarea name="signal_images_urls" rows="2" placeholder="https://example.com/win1.jpg&#10;https://example.com/win2.jpg" class="w-full neumorphic-inset px-4 py-2 rounded-xl outline-none text-gray-700 text-sm"></textarea>
                            </div>
                        </div>

                        <div class="grid grid-cols-1 md:grid-cols-2 gap-4 mb-3">
                            <div>
                                <label class="block text-xs font-semibold text-gray-600 mb-1">How Images Are Picked:</label>
                                <select name="signal_image_mode" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm">
                                    <option value="random" {% if json_data.get('signal_image_mode', 'random') != 'sequence' %}selected{% endif %}>Smart Shuffle (No back-to-back repeat)</option>
                                    <option value="sequence" {% if json_data.get('signal_image_mode') == 'sequence' %}selected{% endif %}>In Order (1 &rarr; 2 &rarr; 3 &rarr; repeat)</option>
                                </select>
                            </div>
                            <div>
                                <label class="block text-xs font-semibold text-gray-600 mb-1">Extra Trigger Words (Optional, comma-separated):</label>
                                <input type="text" name="signal_image_keywords" value="{{ json_data.get('signal_image_keywords', '') }}" placeholder="Leave blank for automatic Mines detection" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm">
                            </div>
                        </div>

                        {% if signal_image_previews %}
                        <div class="mt-3">
                            <p class="text-xs font-semibold text-gray-600 mb-2">Uploaded Signal Images ({{ signal_image_previews|length }}):</p>
                            <div class="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-6 gap-3">
                                {% for simg in signal_image_previews %}
                                <div class="bg-white/60 rounded-xl p-2 border border-gray-200 flex flex-col items-center">
                                    <img src="{{ simg.preview_url }}" alt="{{ simg.name }}" class="w-full h-20 object-cover rounded-lg mb-1.5">
                                    <span class="text-[10px] text-gray-600 truncate w-full text-center">{{ simg.name }}</span>
                                    <label class="inline-flex items-center mt-1 text-[10px] text-red-600 font-semibold cursor-pointer">
                                        <input type="checkbox" name="delete_signal_ids[]" value="{{ simg.id }}" class="mr-1"> Remove
                                    </label>
                                </div>
                                {% endfor %}
                            </div>
                        </div>
                        {% endif %}
                    </div>

                    <div class="mt-6 pt-6 border-t border-gray-300/50">
                        <input type="hidden" name="payment_section_present" value="1">
                        <label class="block text-sm font-bold text-gray-800 mb-1"><i class="fa-solid fa-wallet mr-1 text-indigo-600"></i> Account Details Protection (Strip or Replace)</label>
                        <p class="text-xs text-gray-500 mb-3">Automatically catches multi-line bank accounts (Bank, Account Number, Account Name, Opay/Kuda/Access/IBAN, etc.) and crypto wallets while leaving regular <i>"create an account"</i> text untouched.</p>
                        {% set _pay_mode = 'off' if not json_data.get('strip_payment_details', False) else ('replace' if json_data.get('payment_details_mode') == 'replace' and json_data.get('payment_replacement_text') else 'strip') %}
                        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                            <div>
                                <label class="block text-xs font-semibold text-gray-600 mb-1">Action When Account Details Are Found:</label>
                                <select name="payment_action" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm">
                                    <option value="off" {% if _pay_mode == 'off' %}selected{% endif %}>Off (Do not change)</option>
                                    <option value="strip" {% if _pay_mode == 'strip' %}selected{% endif %}>Smart Strip (Remove competitor accounts)</option>
                                    <option value="replace" {% if _pay_mode == 'replace' %}selected{% endif %}>Replace With My Account Details</option>
                                </select>
                            </div>
                            <div>
                                <label class="block text-xs font-semibold text-gray-600 mb-1">Your Replacement Account Details (Used in Replace mode):</label>
                                <textarea name="payment_replacement_text" rows="3" placeholder="Bank: Opay&#10;Account Number: 8012345678&#10;Account Name: My Name" class="w-full neumorphic-inset px-4 py-2.5 rounded-xl outline-none text-gray-700 text-sm">{{ json_data.get('payment_replacement_text', '') }}</textarea>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- 3. DICTIONARY -->
                <div class="neumorphic-card p-5 md:p-8">
                    <h2 class="text-md md:text-lg font-bold text-gray-800 mb-1">3. Word Replacer</h2>
                    <p class="text-sm text-gray-500 mb-6 border-b border-gray-300/50 pb-4">Define specific words or phrases to find and swap.</p>
                    
                    <div id="swaps-container" class="space-y-3 md:space-y-4">
                        <!-- Existing Swaps -->
                        {% for old_text, new_text in json_data.get('text_swaps', {}).items() %}
                        <div class="flex flex-col md:flex-row md:items-center space-y-2 md:space-y-0 md:space-x-4 group bg-white/30 p-3 md:p-0 rounded-xl md:bg-transparent">
                            <input type="text" name="old_text[]" value="{{ old_text }}" class="w-full md:flex-1 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm" placeholder="Find this word...">
                            <i class="fa-solid fa-arrow-down md:fa-arrow-right text-gray-400 text-center block"></i>
                            <input type="text" name="new_text[]" value="{{ new_text }}" class="w-full md:flex-1 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm" placeholder="Replace with...">
                            <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 px-2 pt-2 md:pt-0 self-end md:self-auto opacity-100 md:opacity-0 md:group-hover:opacity-100 transition text-sm"><i class="fa-solid fa-trash mr-1 md:mr-0"></i><span class="md:hidden">Remove</span></button>
                        </div>
                        {% endfor %}
                        
                        <!-- Empty Row for new entry -->
                        <div class="flex flex-col md:flex-row md:items-center space-y-2 md:space-y-0 md:space-x-4 group swap-row bg-white/30 p-3 md:p-0 rounded-xl md:bg-transparent">
                            <input type="text" name="old_text[]" class="w-full md:flex-1 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm" placeholder="Find this word...">
                            <i class="fa-solid fa-arrow-down md:fa-arrow-right text-gray-400 text-center block"></i>
                            <input type="text" name="new_text[]" class="w-full md:flex-1 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm" placeholder="Replace with...">
                            <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 px-2 pt-2 md:pt-0 self-end md:self-auto opacity-100 md:opacity-0 md:group-hover:opacity-100 transition text-sm"><i class="fa-solid fa-trash mr-1 md:mr-0"></i><span class="md:hidden">Remove</span></button>
                        </div>
                    </div>
                    
                    <button type="button" onclick="addRow()" class="mt-4 text-sm font-semibold text-gray-600 hover:text-gray-900 flex items-center bg-white/40 px-4 py-3 rounded-lg shadow-sm w-full justify-center md:w-auto md:justify-start">
                        <i class="fa-solid fa-plus mr-2"></i> Add Another Row
                    </button>
                    
                
        <script>
                        function addRow() {
                            const container = document.getElementById('swaps-container');
                            const row = document.createElement('div');
                            row.className = 'flex flex-col md:flex-row md:items-center space-y-2 md:space-y-0 md:space-x-4 group swap-row mt-4 bg-white/30 p-3 md:p-0 rounded-xl md:bg-transparent';
                            row.innerHTML = `
                                <input type="text" name="old_text[]" class="w-full md:flex-1 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm" placeholder="Find this word...">
                                <i class="fa-solid fa-arrow-down md:fa-arrow-right text-gray-400 text-center block"></i>
                                <input type="text" name="new_text[]" class="w-full md:flex-1 neumorphic-inset px-4 py-3 rounded-xl outline-none text-gray-700 text-sm" placeholder="Replace with...">
                                <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 px-2 pt-2 md:pt-0 self-end md:self-auto opacity-100 md:opacity-0 md:group-hover:opacity-100 transition text-sm"><i class="fa-solid fa-trash mr-1 md:mr-0"></i><span class="md:hidden">Remove</span></button>
                            `;
                            container.appendChild(row);
                        }
                    </script>
                </div>

                <div class="pt-4 flex justify-end">
                    <button type="submit" class="w-full md:w-auto bg-blue-600 hover:bg-blue-700 text-white px-10 py-4 rounded-xl font-bold shadow-lg transition transform hover:-translate-y-1">
                        <i class="fa-solid fa-check mr-2"></i> Save & Apply Changes
                    </button>
                </div>
            </form>
        </div>
        {% endif %}
    </main>
    {% endif %}


<!-- Feedback Modal -->
<div id="feedbackModal" class="fixed inset-0 bg-black bg-opacity-70 hidden items-center justify-center z-50 p-4 backdrop-blur-sm transition-opacity duration-300" style="display:none;">
    <div class="bg-gray-900 border border-gray-700 rounded-2xl w-full max-w-md overflow-hidden shadow-2xl transform transition-all">
        <div class="p-6">
            <div class="flex justify-between items-center mb-4">
                <h3 class="text-xl font-bold text-white flex items-center gap-2">
                    <svg class="w-7 h-7 text-yellow-400" fill="none" stroke="currentColor" viewBox="0 0 24 24" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
    <path d="M9 18h6"></path><path d="M10 22h4"></path><path d="M15.09 14c.18-.98.65-1.74 1.41-2.5A4.65 4.65 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .23 2.23 1.5 3.5A4.61 4.61 0 0 1 8.91 14"></path>
</svg> Help Us Improve
                </h3>
                <button onclick="closeFeedbackModal()" class="text-gray-400 hover:text-white transition-colors">
                    <svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"></path></svg>
                </button>
            </div>
            <p class="text-gray-300 text-sm mb-6">What feature should we build next?</p>
            <textarea id="feedbackText" rows="4" class="w-full bg-gray-800 border border-gray-700 rounded-xl px-4 py-3 text-white focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 transition-all placeholder-gray-500"></textarea>
            <button onclick="submitFeedback(this)" class="w-full mt-6 bg-gradient-to-r from-blue-600 to-purple-600 text-white rounded-xl py-3 font-semibold shadow-lg hover:from-blue-500 hover:to-purple-500 transition-all flex items-center justify-center gap-2">
                <span>Send to Developer</span>
            </button>
        </div>
    </div>
</div>
\n<script>\n
const shouldPopupFeedback = {{ 'true' if (json_data is defined and json_data.get('should_popup_feedback')) else 'false' }};

document.addEventListener('DOMContentLoaded', function() {
    if (shouldPopupFeedback && !sessionStorage.getItem('feedbackClosed')) {
        setTimeout(() => {
            const m = document.getElementById('feedbackModal');
            if(m) { m.classList.remove('hidden'); m.style.display = 'flex'; }
        }, 1500);
    }
});

function closeFeedbackModal() {
    const m = document.getElementById('feedbackModal');
    if(m) { m.classList.add('hidden'); m.style.display = 'none'; }
    sessionStorage.setItem('feedbackClosed', 'true');
}

async function submitFeedback(btn) {
    const text = document.getElementById('feedbackText').value.trim();
    if (!text) return;
    
    const originalContent = btn.innerHTML;
    btn.innerHTML = 'Sending...';
    
    try {
        await fetch('/api/feedback', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({text: text})
        });
        
        btn.innerHTML = 'Sent!';
        setTimeout(() => { closeFeedbackModal(); }, 1000);
    } catch(e) {
        btn.innerHTML = originalContent;
        alert('Failed to send.');
    }
}

function selectThreeDisconnectedTenants() {
    const targets = ['7531221514', '7600806544', '8094046191'];
    document.querySelectorAll('input[name="broadcast_recipient"]').forEach(cb => {
        cb.checked = targets.includes(cb.value);
    });
}

function selectAllTenants(status) {
    document.querySelectorAll('input[name="broadcast_recipient"]').forEach(cb => {
        cb.checked = status;
    });
}

function fillWpStudioPromoPreset() {
    const nameEl = document.getElementById('inp-web-promo-bot-name');
    const pitchEl = document.getElementById('inp-web-promo-bot-pitch');
    const handleEl = document.getElementById('inp-web-promo-bot-handle');
    if (nameEl) nameEl.value = 'WP Studio';
    if (pitchEl) pitchEl.value = 'Generate scripts, storyboards, visual scenes, and ready-to-build creative projects fast right from Telegram.';
    if (handleEl && !handleEl.value.trim()) handleEl.focus();
}

async function generateBroadcastAi(mode) {
    const promptInput = document.getElementById('inp-admin-custom-ai-prompt');
    const promptVal = promptInput ? promptInput.value.trim() : '';
    const botName = document.getElementById('inp-web-promo-bot-name')?.value.trim() || '';
    const botHandle = document.getElementById('inp-web-promo-bot-handle')?.value.trim() || '';
    const botPitch = document.getElementById('inp-web-promo-bot-pitch')?.value.trim() || '';
    const statusBadge = document.getElementById('broadcast-status-badge');
    const btnQuick = document.getElementById('btn-quick-reconnect-ai');
    const btnCustom = document.getElementById('btn-custom-ai-gen');
    const btnPromo = document.getElementById('btn-web-promo-ai');

    if (mode === 'custom' && !promptVal) {
        alert('Please enter instructions for the AI generator.');
        return;
    }
    if (mode === 'promote_bot' && !botHandle) {
        alert('Please enter the bot @username or t.me link you want to promote.');
        return;
    }

    if (btnQuick) btnQuick.disabled = true;
    if (btnCustom) btnCustom.disabled = true;
    if (btnPromo) btnPromo.disabled = true;
    if (statusBadge) {
        statusBadge.classList.remove('hidden', 'text-red-600', 'text-green-600');
        statusBadge.classList.add('text-blue-600');
        statusBadge.innerText = 'Generating message with Gemini...';
    }

    try {
        const payload = mode === 'promote_bot'
            ? { intent: 'promote_bot', bot_name: botName, bot_handle: botHandle, prompt: botPitch }
            : { intent: mode === 'reconnect' ? 'reconnect' : 'custom', prompt: mode === 'reconnect' ? '' : promptVal };
        const res = await fetch('/api/admin_ai_generate_broadcast', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (data.success && data.generated_message) {
            document.getElementById('inp-broadcast-message').value = data.generated_message;
            if (data.suggested_button_text) {
                document.getElementById('inp-broadcast-btn-text').value = data.suggested_button_text;
            }
            if (data.suggested_button_url) {
                document.getElementById('inp-broadcast-btn-url').value = data.suggested_button_url;
            }
            if (mode === 'reconnect') {
                selectThreeDisconnectedTenants();
            } else if (mode === 'promote_bot') {
                selectAllTenants(true);
            }
            if (statusBadge) {
                statusBadge.classList.remove('text-blue-600');
                statusBadge.classList.add('text-green-600');
                statusBadge.innerText = 'AI message generated successfully.';
            }
        } else {
            alert('Failed to generate: ' + (data.error || 'Unknown error'));
            if (statusBadge) {
                statusBadge.classList.remove('text-blue-600');
                statusBadge.classList.add('text-red-600');
                statusBadge.innerText = 'Generation failed.';
            }
        }
    } catch (e) {
        alert('Network error while generating message: ' + e);
        if (statusBadge) {
            statusBadge.classList.remove('text-blue-600');
            statusBadge.classList.add('text-red-600');
            statusBadge.innerText = 'Network error.';
        }
    } finally {
        if (btnQuick) btnQuick.disabled = false;
        if (btnCustom) btnCustom.disabled = false;
        if (btnPromo) btnPromo.disabled = false;
    }
}

function previewWebBroadcastImage(input) {
    const file = input && input.files && input.files[0];
    const prev = document.getElementById('web-broadcast-img-preview');
    const clearBtn = document.getElementById('btn-clear-web-broadcast-img');
    if (file && prev) {
        const reader = new FileReader();
        reader.onload = (e) => {
            prev.src = e.target.result;
            prev.classList.remove('hidden');
            if (clearBtn) clearBtn.classList.remove('hidden');
        };
        reader.readAsDataURL(file);
    } else if (prev) {
        prev.src = '';
        prev.classList.add('hidden');
        if (clearBtn) clearBtn.classList.add('hidden');
    }
}

function clearWebBroadcastImage() {
    const inp = document.getElementById('inp-broadcast-image-file');
    const urlInp = document.getElementById('inp-broadcast-image-url');
    const prev = document.getElementById('web-broadcast-img-preview');
    const clearBtn = document.getElementById('btn-clear-web-broadcast-img');
    if (inp) inp.value = '';
    if (urlInp) urlInp.value = '';
    if (prev) { prev.src = ''; prev.classList.add('hidden'); }
    if (clearBtn) clearBtn.classList.add('hidden');
}

async function sendAdminBroadcastFromWeb(previewOnly = false) {
    const msg = document.getElementById('inp-broadcast-message').value.trim();
    const btnText = document.getElementById('inp-broadcast-btn-text').value.trim();
    const btnUrl = document.getElementById('inp-broadcast-btn-url').value.trim();
    const imageFile = document.getElementById('inp-broadcast-image-file')?.files?.[0] || null;
    const imageUrl = document.getElementById('inp-broadcast-image-url')?.value.trim() || '';
    const statusBadge = document.getElementById('broadcast-status-badge');
    const sendBtn = document.getElementById('btn-send-admin-broadcast');
    const prevBtn = document.getElementById('btn-preview-admin-broadcast');

    const selectedRecipients = [];
    document.querySelectorAll('input[name="broadcast_recipient"]:checked').forEach(cb => {
        selectedRecipients.push(cb.value);
    });

    if (!previewOnly && selectedRecipients.length === 0) {
        alert('Please select at least one recipient.');
        return;
    }
    if (!msg) {
        alert('Please enter or generate a message to broadcast.');
        return;
    }
    if (btnText && !btnUrl) {
        alert('Please enter a URL for the button.');
        return;
    }

    const confirmText = previewOnly
        ? 'Send a private test preview of this message to your Admin Telegram DM?'
        : ('Are you sure you want to send this broadcast to ' + selectedRecipients.length + ' recipient(s)?');
    if (!confirm(confirmText)) {
        return;
    }

    if (sendBtn) sendBtn.disabled = true;
    if (prevBtn) prevBtn.disabled = true;
    if (statusBadge) {
        statusBadge.classList.remove('hidden', 'text-red-600', 'text-green-600');
        statusBadge.classList.add('text-blue-600');
        statusBadge.innerText = previewOnly ? 'Sending preview to Admin...' : 'Sending broadcast...';
    }

    try {
        let fetchOpts;
        if (imageFile) {
            const fd = new FormData();
            fd.append('message', msg);
            fd.append('button_text', btnText);
            fd.append('button_url', btnUrl);
            fd.append('recipients', previewOnly ? 'preview_admin' : JSON.stringify(selectedRecipients));
            fd.append('preview', previewOnly ? 'true' : 'false');
            fd.append('image_url', imageUrl);
            fd.append('image', imageFile);
            fetchOpts = { method: 'POST', body: fd };
        } else {
            fetchOpts = {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    message: msg,
                    button_text: btnText,
                    button_url: btnUrl,
                    image_url: imageUrl,
                    recipients: previewOnly ? 'preview_admin' : selectedRecipients,
                    preview: !!previewOnly
                })
            };
        }
        const res = await fetch('/api/admin_broadcast', fetchOpts);
        const data = await res.json();
        if (data.success) {
            alert(previewOnly
                ? 'Test preview delivered to Admin DM.'
                : ('Broadcast sent successfully: delivered to ' + data.sent + ' of ' + data.total + ' recipients.'));
            if (statusBadge) {
                statusBadge.classList.remove('text-blue-600');
                statusBadge.classList.add('text-green-600');
                statusBadge.innerText = previewOnly ? 'Preview delivered to Admin.' : ('Delivered to ' + data.sent + ' / ' + data.total + ' recipients.');
            }
        } else {
            alert('Broadcast failed: ' + (data.error || 'Unknown error'));
            if (statusBadge) {
                statusBadge.classList.remove('text-blue-600');
                statusBadge.classList.add('text-red-600');
                statusBadge.innerText = 'Broadcast failed.';
            }
        }
    } catch (e) {
        alert('Network error while sending broadcast: ' + e);
        if (statusBadge) {
            statusBadge.classList.remove('text-blue-600');
            statusBadge.classList.add('text-red-600');
            statusBadge.innerText = 'Network error.';
        }
    } finally {
        if (sendBtn) sendBtn.disabled = false;
        if (prevBtn) prevBtn.disabled = false;
    }
}
\n</script>\n</body>
</html>
"""

@app.route('/')
def index():
    tab = request.args.get('tab', 'dashboard')
    chat_id = session.get('chat_id')
    role = session.get('role')
    
    # Check Online Status via Heartbeat
    import time
    is_online = False
    try:
        with open('status.json', 'r') as f:
            status_data = json.load(f)
            if time.time() - status_data.get('last_seen', 0) < 20:
                is_online = True
    except:
        pass
        
    if not session.get('logged_in'):
        return render_template_string(HTML_TEMPLATE, env_data={}, json_data={}, tab=tab, is_online=is_online)
        
    from database_manager import get_user_data, get_tenants, get_stats, save_user_data
    user_data = get_user_data(chat_id) if chat_id else {}
    
    if chat_id:
        submitted = user_data.get("feedback_submitted_count", 0)
        user_data["should_popup_feedback"] = (submitted < 3)
    
    env_data = {
        'API_ID': user_data.get('api_id', ''),
        'API_HASH': user_data.get('api_hash', ''),
        'SESSION_STRING': user_data.get('session_string', ''),
        'SOURCE_CHANNELS': ", ".join(user_data.get('sources', [])),
        'TARGET_CHANNELS': ", ".join(user_data.get('targets', []))
    }
    
    json_data = user_data
    signal_image_previews = format_signal_images_for_api(chat_id, user_data.get('signal_images', [])) if chat_id else []
    
    tenants = []
    stats = {"total": 0, "today": 0}
    if role == 'admin':
        tenants = get_tenants()
        stats = get_stats()
        import datetime
        if stats.get("date") != str(datetime.date.today()):
            stats["today"] = 0
                
    return render_template_string(HTML_TEMPLATE, env_data=env_data, json_data=json_data, signal_image_previews=signal_image_previews, tab=tab, is_online=is_online, tenants=tenants, stats=stats)

@app.route('/login', methods=['POST'])
def login():
    role = request.form.get('role', 'tenant')
    password = request.form.get('password', '')
    
    if role == 'admin':
        if password != os.getenv('ADMIN_ID', '5628105961'):
            return "Invalid Admin ID", 401
        session['chat_id'] = password
    else:
        from database_manager import get_tenants
        if password not in get_tenants():
            return "Tenant ID not found. Make sure the Admin has added your Telegram ID.", 401
        session['chat_id'] = password
        
    session['logged_in'] = True
    session['role'] = role
    return redirect(url_for('index', tab='dashboard' if role == 'tenant' else 'admin'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

@app.route('/add_tenant', methods=['POST'])
def add_tenant():
    if session.get('role') != 'admin':
        return "Unauthorized", 401
    
    tenant_id = request.form.get('tenant_id', '').strip()
    if tenant_id:
        from database_manager import get_tenants, save_tenants
        tenants = get_tenants()
        if tenant_id not in tenants:
            tenants.append(tenant_id)
            save_tenants(tenants)
    return redirect(url_for('index', tab='admin'))

@app.route('/remove_tenant', methods=['POST'])
def remove_tenant():
    if session.get('role') != 'admin':
        return "Unauthorized", 401
    
    tenant_id = request.form.get('tenant_id', '').strip()
    if tenant_id:
        from database_manager import get_tenants, save_tenants
        tenants = get_tenants()
        if tenant_id in tenants:
            tenants.remove(tenant_id)
            save_tenants(tenants)
    return redirect(url_for('index', tab='admin'))

@app.route('/update_admin', methods=['POST'])
def update_admin():
    if session.get('role') != 'admin':
        return "Unauthorized", 401
        
    chat_id = session.get('chat_id')
    from database_manager import get_user_data, save_user_data
    user_data = get_user_data(chat_id)
    user_data['api_id'] = request.form.get('api_id', '')
    user_data['api_hash'] = request.form.get('api_hash', '')
    user_data['session_string'] = request.form.get('session_string', '')
    save_user_data(chat_id, user_data)
    
    return redirect(url_for('index', tab='admin'))

@app.route('/update_tenant', methods=['POST'])
def update_tenant():
    if not session.get('logged_in'):
        return "Unauthorized", 401

    chat_id = session.get('chat_id')
    from database_manager import get_user_data, save_user_data
    user_data = get_user_data(chat_id)
    
    # Save routing
    sources_str = request.form.get('sources', '')
    targets_str = request.form.get('targets', '')
    user_data['sources'] = [x.strip() for x in sources_str.split(',') if x.strip()]
    user_data['targets'] = [x.strip() for x in targets_str.split(',') if x.strip()]
    
    # Save text swaps
    old_texts = request.form.getlist('old_text[]')
    new_texts = request.form.getlist('new_text[]')
    text_swaps = {}
    for old, new in zip(old_texts, new_texts):
        if old.strip():
            text_swaps[old] = new
    user_data['text_swaps'] = text_swaps
            
    # Handle Image Upload or URL
    if 'remove_image' in request.form:
        user_data['image_swap_path'] = ''
        user_data['image_swap_url'] = ''
    else:
        url_input = request.form.get('image_url', '').strip()
        if url_input:
            user_data['image_swap_url'] = url_input
            user_data['image_swap_path'] = '' 
        
        if 'image_upload' in request.files:
            file = request.files['image_upload']
            if file.filename:
                filename = secure_filename(file.filename)
                os.makedirs(os.path.join('database', 'images'), exist_ok=True)
                filepath = os.path.join('database', 'images', f"{chat_id}.jpg")
                file.save(filepath)
                user_data['image_swap_path'] = filepath
                user_data['image_swap_url'] = ''
            
    user_data["replace_all_usernames_with"] = request.form.get('global_username', '').strip()
    user_data["replace_all_links_with"] = request.form.get('global_link', '').strip()
    user_data["exclude_link_keywords"] = request.form.get('exclude_link_keywords', '').strip()

    link_matches = request.form.getlist('link_match[]')
    link_replaces = request.form.getlist('link_replace[]')
    link_rules = []
    for lm, lr in zip(link_matches, link_replaces):
        lm_clean = lm.strip()
        if lm_clean:
            link_rules.append({"match": lm_clean, "replace": lr.strip()})
    user_data["link_rules"] = link_rules

    if request.form.get('signal_section_present') == '1':
        from database_manager import MAX_SIGNAL_IMAGES, delete_signal_image_blob
        user_data['signal_image_enabled'] = ('signal_image_enabled' in request.form)
        mode_val = request.form.get('signal_image_mode', 'random').strip().lower()
        user_data['signal_image_mode'] = mode_val if mode_val in ('random', 'sequence') else 'random'
        user_data['signal_image_keywords'] = request.form.get('signal_image_keywords', '').strip()[:400]

        delete_ids = {str(x).strip() for x in request.form.getlist('delete_signal_ids[]') if str(x).strip()}
        kept_imgs = []
        for item in (user_data.get('signal_images') or []):
            if str(item.get('id') or '') in delete_ids:
                delete_signal_image_blob(chat_id, item)
            else:
                kept_imgs.append(item)

        uploaded_recs, _ = _process_signal_file_uploads(chat_id, request.files.getlist('signal_images_upload[]'), max(0, MAX_SIGNAL_IMAGES - len(kept_imgs)))
        kept_imgs.extend(uploaded_recs)
        url_recs = _build_signal_url_records(request.form.get('signal_images_urls', ''), max(0, MAX_SIGNAL_IMAGES - len(kept_imgs)))
        kept_imgs.extend(url_recs)
        user_data['signal_images'] = kept_imgs
        if (uploaded_recs or url_recs) and kept_imgs:
            user_data['signal_image_enabled'] = True

    if request.form.get('payment_section_present') == '1':
        pay_act = request.form.get('payment_action', 'off').strip().lower()
        rep_txt = request.form.get('payment_replacement_text', '').strip()[:1200]
        user_data['payment_replacement_text'] = rep_txt
        if pay_act == 'replace' and rep_txt:
            user_data['strip_payment_details'] = True
            user_data['payment_details_mode'] = 'replace'
        elif pay_act in ('strip', 'replace'):
            user_data['strip_payment_details'] = True
            user_data['payment_details_mode'] = 'strip'
        else:
            user_data['strip_payment_details'] = False

    save_user_data(chat_id, user_data)
        
    return redirect(url_for('index', tab='dashboard'))

MINIAPP_HTML_PATH = os.path.join(os.path.dirname(__file__), 'miniapp_template.html')

def get_miniapp_html():
    if os.path.exists(MINIAPP_HTML_PATH):
        with open(MINIAPP_HTML_PATH, 'r', encoding='utf-8') as f:
            return f.read()
    return "<h1>Mini App Template Missing</h1>"

# --- AUTHENTICATION & SECURITY VAULT GUARDS ---

import hmac
import hashlib
from urllib.parse import parse_qsl

def verify_telegram_init_data(init_data_str):
    bot_token = os.getenv("BOT_TOKEN")
    if not init_data_str or not bot_token:
        return None
    try:
        parsed_data = dict(parse_qsl(init_data_str, keep_blank_values=True))
        if 'hash' not in parsed_data:
            return None
        received_hash = parsed_data.pop('hash')
        data_check_string = '\n'.join(f"{k}={v}" for k, v in sorted(parsed_data.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode('utf-8'), hashlib.sha256).digest()
        calc_hash = hmac.new(secret_key, data_check_string.encode('utf-8'), hashlib.sha256).hexdigest()
        if hmac.compare_digest(calc_hash, received_hash):
            user_json = parsed_data.get('user')
            if user_json:
                u = json.loads(user_json)
                uid = str(u.get('id'))
                try:
                    from database_manager import get_user_data, save_user_data
                    first = str(u.get('first_name', '')).strip()
                    last = str(u.get('last_name', '')).strip()
                    uname = str(u.get('username', '')).strip()
                    disp = f"{first} {last}".strip()
                    if uname:
                        disp = f"{disp} (@{uname})" if disp else f"@{uname}"
                    if disp:
                        ud = get_user_data(uid)
                        if ud and ud.get('display_name') != disp:
                            ud['display_name'] = disp
                            save_user_data(uid, ud)
                except Exception:
                    pass
                return uid
            return parsed_data.get('query_id')
        return None
    except Exception as e:
        print(f"initData verification error: {e}")
        return None

def make_studio_token(user_id):
    secret = (app.secret_key or "super_secret_key_for_session").encode('utf-8')
    sig = hmac.new(secret, str(user_id).encode('utf-8'), hashlib.sha256).hexdigest()[:24]
    return f"{user_id}:{sig}"

def verify_studio_token(token):
    if not token or ':' not in token:
        return None
    try:
        user_id, sig = token.split(':', 1)
        expected = make_studio_token(user_id)
        if hmac.compare_digest(token, expected):
            return str(user_id)
    except:
        pass
    return None


def make_signal_image_sig(user_id, img_id):
    secret = (app.secret_key or "super_secret_key_for_session").encode('utf-8')
    return hmac.new(secret, f"sigimg:{user_id}:{img_id}".encode('utf-8'), hashlib.sha256).hexdigest()[:24]


def verify_signal_image_sig(user_id, img_id, sig):
    if not sig:
        return False
    return hmac.compare_digest(str(sig), make_signal_image_sig(user_id, img_id))


def format_signal_images_for_api(user_id, images):
    formatted = []
    for idx, item in enumerate(images or []):
        if not isinstance(item, dict):
            continue
        img_id = str(item.get("id") or f"img_{idx}")
        ext_url = str(item.get("url") or "").strip()
        if ext_url.lower().startswith(("http://", "https://")):
            preview = ext_url
            is_url = True
        else:
            sig = make_signal_image_sig(user_id, img_id)
            preview = f"/api/signal_image/{user_id}/{img_id}?sig={sig}"
            is_url = False
        formatted.append({
            "id": img_id,
            "name": item.get("name") or (ext_url.split("/")[-1] if is_url else f"{img_id}.jpg"),
            "preview_url": preview,
            "url": ext_url if is_url else "",
            "is_url": is_url,
            "size": item.get("size", 0),
        })
    return formatted


def _process_signal_file_uploads(user_id, files_list, remaining_slots=30, id_prefix="sig_"):
    from database_manager import save_signal_image_bytes
    saved = []
    errors = []
    max_file_bytes = 10 * 1024 * 1024
    for f in (files_list or []):
        fname = str(getattr(f, 'filename', '') or '').strip()
        if not fname:
            continue
        if len(saved) >= remaining_slots:
            errors.append(f"Skipped {fname}: pool limit reached (max 30 images).")
            continue
        raw = f.read()
        if not raw:
            errors.append(f"{fname} was empty.")
            continue
        if len(raw) > max_file_bytes:
            errors.append(f"{fname} is larger than 10MB.")
            continue
        img_id = f"{id_prefix}{uuid.uuid4().hex[:12]}"
        try:
            rec = save_signal_image_bytes(user_id, img_id, raw, orig_name=secure_filename(fname) or fname)
            saved.append(rec)
        except Exception:
            errors.append(f"{fname} is not a valid image file.")
    return saved, errors


def _build_signal_url_records(raw_urls, remaining_slots=30, id_prefix="sig_"):
    import re
    recs = []
    if not raw_urls:
        return recs
    items = raw_urls if isinstance(raw_urls, list) else re.split(r'[\r\n\s]+', str(raw_urls))
    for u in items:
        clean = str(u or '').strip()
        if not clean or not clean.lower().startswith(('http://', 'https://')):
            continue
        if len(recs) >= remaining_slots:
            break
        img_id = f"{id_prefix}{uuid.uuid4().hex[:12]}"
        name = clean.split('?')[0].rstrip('/').split('/')[-1] or f"{img_id}.jpg"
        recs.append({
            "id": img_id,
            "name": name[:120],
            "path": "",
            "url": clean,
            "media_key": "",
            "ext": "jpg",
            "size": 0,
            "created_at": int(time.time()),
        })
    return recs

def get_authenticated_user():
    # 1. Telegram Init Data (Header or query/body param)
    init_data = request.headers.get('X-Telegram-Init-Data') or request.args.get('init_data')
    if not init_data and request.is_json:
        init_data = (request.get_json(silent=True) or {}).get('init_data')
    if init_data:
        tg_user_id = verify_telegram_init_data(init_data)
        if tg_user_id:
            return str(tg_user_id)

    # 2. Studio Token (Header or query/body param)
    token = request.headers.get('X-Studio-Token') or request.args.get('token')
    if not token and request.is_json:
        token = (request.get_json(silent=True) or {}).get('token')
    if token:
        token_user_id = verify_studio_token(token)
        if token_user_id:
            return str(token_user_id)

    # 3. Flask Session
    if session.get('logged_in') and session.get('chat_id'):
        return str(session.get('chat_id'))
    if session.get('miniapp_user'):
        return str(session.get('miniapp_user'))

    return None

def check_permission(target_user_id, allow_paused=False):
    auth_user = get_authenticated_user()
    if not auth_user:
        return None, (jsonify({"error": "Unauthorized. Studio is locked.", "locked": True}), 401)
    
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    is_admin = (auth_user == admin_id)
    
    eff_user = str(target_user_id) if target_user_id else auth_user
    if target_user_id:
        target_str = str(target_user_id)
        if not is_admin and auth_user != target_str:
            return None, (jsonify({"error": "Forbidden: You cannot access or modify another tenant's account.", "locked": False}), 403)
        eff_user = target_str

    if not is_admin and not allow_paused:
        from database_manager import get_user_data
        ud = get_user_data(eff_user)
        if ud.get('pro_paused') or (ud.get('pro_expired_at') and not ud.get('is_pro')):
            return None, (jsonify({
                "error": "Your PRO subscription has expired. All features and forwarders are paused until renewed. Please contact @apklord55 to unpause.",
                "pro_paused": True
            }), 403)
            
    return eff_user, None

@app.route('/api/auth_check', methods=['POST'])
def api_auth_check():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user:
        return jsonify({
            "authenticated": True,
            "user_id": auth_user,
            "is_admin": (auth_user == admin_id),
            "token": make_studio_token(auth_user)
        })
    return jsonify({"authenticated": False, "locked": True}), 401

@app.route('/api/unlock_studio', methods=['POST'])
def api_unlock_studio():
    data = request.get_json(silent=True) or {}
    passcode = str(data.get('passcode', '')).strip()
    target_user_id = str(data.get('user_id', '')).strip()
    
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    from database_manager import get_tenants, get_user_data
    
    # 1. Check Master Admin verification
    admin_data = get_user_data(admin_id)
    admin_pins = [admin_id, "admin"]
    if admin_data.get('deletion_pin'):
        admin_pins.append(str(admin_data.get('deletion_pin')))
    if os.getenv("ADMIN_PIN"):
        admin_pins.append(str(os.getenv("ADMIN_PIN")))
        
    if passcode in admin_pins:
        resolved_user = target_user_id if target_user_id else admin_id
        session['chat_id'] = admin_id
        session['miniapp_user'] = admin_id
        session['logged_in'] = True
        return jsonify({
            "success": True, 
            "token": make_studio_token(admin_id), 
            "user_id": resolved_user, 
            "is_admin": True,
            "message": "Admin authenticated"
        })
        
    # 2. Check if passcode matches a registered Tenant ID directly
    tenants = [str(t) for t in get_tenants()]
    if passcode in tenants:
        session['chat_id'] = passcode
        session['miniapp_user'] = passcode
        session['logged_in'] = True
        return jsonify({
            "success": True, 
            "token": make_studio_token(passcode), 
            "user_id": passcode, 
            "is_admin": False,
            "message": "Tenant authenticated"
        })
        
    # 3. Check if passcode matches a tenant's security deletion_pin
    if target_user_id and target_user_id in tenants:
        ud = get_user_data(target_user_id)
        if ud.get('deletion_pin') and str(ud.get('deletion_pin')) == passcode:
            session['chat_id'] = target_user_id
            session['miniapp_user'] = target_user_id
            session['logged_in'] = True
            return jsonify({
                "success": True, 
                "token": make_studio_token(target_user_id), 
                "user_id": target_user_id, 
                "is_admin": False,
                "message": "Tenant PIN authenticated"
            })
            
    return jsonify({"error": "Invalid Passcode or PIN. Access denied."}), 401

@app.route('/api/lock_studio', methods=['POST'])
def api_lock_studio():
    session.pop('miniapp_user', None)
    return jsonify({"success": True, "locked": True})

def get_tenant_display_name(tenant_id, ud, admin_id):
    tenant_id = str(tenant_id)
    name = ud.get('display_name') or ud.get('name') or ud.get('first_name')
    if name:
        return name
    if ud.get('username'):
        return "@" + ud.get('username').replace("@", "")
    rep_user = ud.get('replace_all_usernames_with', '').strip()
    if rep_user:
        return rep_user.replace("https://t.me/", "@").replace("t.me/", "@")
    if tenant_id == admin_id:
        return "Admin (@apklord55)"
    if tenant_id == "7600806544":
        return "Coach Dora (@Coachdora1)"
    if tenant_id == "8094046191":
        return "Pretty Fidel (@PrettyFidel1)"
    if tenant_id == "7531221514":
        return "Mr Unknown (@mrunknown75755)"
    return f"Tenant {tenant_id[-4:]}"

@app.route('/api/admin_overview', methods=['GET'])
def api_admin_overview():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    from database_manager import get_tenants, get_stats, get_all_users, get_user_data, get_feature_toggles, get_whats_new, FEATURE_CATALOG, build_profiles_summary
    tenants = get_tenants()
    stats = get_stats()
    toggles = get_feature_toggles()
    whats_new = get_whats_new()

    tenant_details = []
    pro_count = 0
    for t in tenants:
        ud = get_user_data(t)
        is_p = ud.get('is_pro', False) or (str(t) == admin_id)
        if is_p:
            pro_count += 1
        prof_sum = build_profiles_summary(t, ud)
        tenant_details.append({
            "tenant_id": str(t),
            "display_name": get_tenant_display_name(t, ud, admin_id),
            "is_pro": is_p,
            "is_vip": prof_sum["is_vip"],
            "profiles_count": len(prof_sum["profiles"]),
            "profile_2_tier_paused": prof_sum["profile_2_tier_paused"],
            "pro_since": ud.get('pro_since'),
            "pro_expiry": ud.get('pro_expiry'),
            "sources_count": len(ud.get('sources', [])),
            "targets_count": len(ud.get('targets', [])),
            "swaps_count": len(ud.get('text_swaps', {})),
            "is_active": ud.get('is_active', False),
            "has_session": bool(ud.get('session_string'))
        })

    free_count = len(tenants) - pro_count

    return jsonify({
        "success": True,
        "is_admin": True,
        "stats": stats,
        "tenants": tenant_details,
        "total_tenants": len(tenants),
        "pro_count": pro_count,
        "free_count": free_count,
        "toggles": toggles,
        "whats_new": whats_new,
        "feature_catalog": FEATURE_CATALOG,
        "api_id": os.getenv("API_ID", ""),
        "api_hash": os.getenv("API_HASH", ""),
        "has_session": bool(os.getenv("SESSION_STRING")),
        "bot_token_configured": bool(os.getenv("BOT_TOKEN")),
        "bot_token_preview": (os.getenv("BOT_TOKEN")[:10] + "...") if os.getenv("BOT_TOKEN") else "",
        "total_users_in_db": len(get_all_users())
    })

@app.route('/api/admin_manage_tenant', methods=['POST'])
def api_admin_manage_tenant():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    action = data.get('action')
    tenant_id = str(data.get('tenant_id', '')).strip()

    if not tenant_id or action not in ['add', 'remove', 'toggle_pro', 'set_name']:
        return jsonify({"error": "Invalid action or tenant ID"}), 400

    from database_manager import get_tenants, save_tenants, get_user_data, save_user_data
    tenants = [str(t) for t in get_tenants()]

    if action == 'add':
        if tenant_id not in tenants:
            tenants.append(tenant_id)
            save_tenants(tenants)
            # Try to notify new tenant via bot
            bot_token = os.getenv('BOT_TOKEN')
            if bot_token:
                try:
                    import requests
                    requests.post(
                        f"https://api.telegram.org/bot{bot_token}/sendMessage",
                        json={"chat_id": tenant_id, "text": "Account Activated!\nThe Administrator has granted you access to the forwarder platform."},
                        timeout=5
                    )
                except: pass
    elif action == 'remove':
        if tenant_id in tenants:
            tenants.remove(tenant_id)
            save_tenants(tenants)
    elif action == 'toggle_pro':
        ud = get_user_data(tenant_id)
        current_pro = ud.get('is_pro', False)
        now = datetime.datetime.now()
        ud['is_pro'] = not current_pro
        if ud['is_pro']:
            lifetime = bool(data.get('lifetime', False))
            if not lifetime:
                try:
                    days = int(data.get('days', 30))
                except (TypeError, ValueError):
                    return jsonify({"error": "Invalid days value"}), 400
                if days < 1 or days > 3650:
                    return jsonify({"error": "Days must be between 1 and 3650"}), 400
                ud['pro_expiry'] = (now + datetime.timedelta(days=days)).isoformat()
            else:
                ud['pro_expiry'] = None
            ud['pro_paused'] = False
            ud.pop('pro_expired_at', None)
            ud.pop('expiry_notified', None)
            ud.pop('expiry_warning_24h_notified', None)
            if not ud.get('pro_since'):
                ud['pro_since'] = now.isoformat()
        else:
            ud['pro_paused'] = True
            ud['pro_expired_at'] = now.isoformat()
            ud['pro_expiry'] = None
        save_user_data(tenant_id, ud)
        return jsonify({
            "success": True,
            "tenant_id": tenant_id,
            "is_pro": ud['is_pro'],
            "pro_paused": ud.get('pro_paused', False),
            "pro_expiry": ud.get('pro_expiry')
        })
    elif action == 'set_name':
        new_name = str(data.get('name', '')).strip()
        if new_name:
            ud = get_user_data(tenant_id)
            ud['display_name'] = new_name
            save_user_data(tenant_id, ud)
            return jsonify({"success": True, "tenant_id": tenant_id, "display_name": new_name})

    return jsonify({"success": True, "tenants": tenants})

@app.route('/api/admin_pro_tenants', methods=['GET'])
def api_admin_pro_tenants():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    from database_manager import get_tenants, get_user_data
    tenants = get_tenants()
    now = datetime.datetime.now()
    pro_list = []
    
    total_pro = 0
    active_count = 0
    expiring_soon_count = 0
    expired_count = 0
    lifetime_count = 0

    for t in tenants:
        ud = get_user_data(t)
        is_p = ud.get('is_pro', False) or (str(t) == admin_id)
        pro_since = ud.get('pro_since')
        pro_expiry = ud.get('pro_expiry')
        pro_expired_at = ud.get('pro_expired_at')

        # We show tenants who are PRO, or who were previously PRO and have an expiration timestamp
        if not is_p and not pro_expired_at:
            continue

        status = "active"
        days_left = None
        hours_left = None
        expires_display = "Lifetime Access"
        time_left_str = "Permanent VIP"

        if is_p:
            total_pro += 1
            if (str(t) == admin_id and not pro_expiry) or not pro_expiry:
                status = "lifetime"
                lifetime_count += 1
                expires_display = "Lifetime Access"
                time_left_str = "Permanent VIP"
            else:
                try:
                    exp_dt = datetime.datetime.fromisoformat(pro_expiry)
                    delta = exp_dt - now
                    total_seconds = delta.total_seconds()
                    days_left = int(total_seconds // 86400)
                    hours_left = int((total_seconds % 86400) // 3600)
                    expires_display = exp_dt.strftime("%b %d, %Y %H:%M")

                    if total_seconds <= 0:
                        status = "expired"
                        expired_count += 1
                        time_left_str = f"Expired {abs(days_left)}d ago"
                    elif total_seconds <= (3 * 86400):  # <= 3 days
                        status = "expiring_soon"
                        expiring_soon_count += 1
                        if days_left == 0:
                            time_left_str = f"{max(1, hours_left)} hours left"
                        else:
                            time_left_str = f"{days_left}d {hours_left}h left"
                    else:
                        status = "active"
                        active_count += 1
                        time_left_str = f"{days_left} days left"
                except Exception:
                    status = "active"
                    active_count += 1
                    time_left_str = "Active"
        else:
            status = "expired"
            expired_count += 1
            if pro_expired_at:
                try:
                    exp_dt = datetime.datetime.fromisoformat(pro_expired_at)
                    expires_display = f"Expired on {exp_dt.strftime('%b %d, %Y')}"
                    time_left_str = f"Expired ({exp_dt.strftime('%b %d')})"
                except:
                    expires_display = "Expired"
                    time_left_str = "Expired"

        since_display = "Active"
        if pro_since:
            try:
                s_dt = datetime.datetime.fromisoformat(pro_since)
                since_display = s_dt.strftime("%b %d, %Y")
            except:
                since_display = str(pro_since)[:10]

        from database_manager import build_profiles_summary
        prof_sum = build_profiles_summary(t, ud)
        pro_list.append({
            "tenant_id": str(t),
            "display_name": get_tenant_display_name(t, ud, admin_id),
            "is_pro": is_p,
            "is_vip": prof_sum["is_vip"],
            "profiles_count": len(prof_sum["profiles"]),
            "profile_2_tier_paused": prof_sum["profile_2_tier_paused"],
            "is_admin": (str(t) == admin_id),
            "pro_since": pro_since,
            "since_display": since_display,
            "pro_expiry": pro_expiry,
            "expires_display": expires_display,
            "time_left_str": time_left_str,
            "status": status,
            "days_left": days_left,
            "hours_left": hours_left,
            "sources_count": len(ud.get('sources', [])),
            "targets_count": len(ud.get('targets', [])),
            "swaps_count": len(ud.get('text_swaps', {})),
            "is_active": ud.get('is_active', False)
        })

    order = {"expiring_soon": 0, "active": 1, "lifetime": 2, "expired": 3}
    pro_list.sort(key=lambda x: (order.get(x["status"], 4), x["days_left"] if x["days_left"] is not None else 9999))

    return jsonify({
        "success": True,
        "pro_tenants": pro_list,
        "summary": {
            "total_pro": total_pro,
            "active": active_count,
            "expiring_soon": expiring_soon_count,
            "expired": expired_count,
            "lifetime": lifetime_count
        }
    })

@app.route('/api/admin_send_tenant_notice', methods=['POST'])
def api_admin_send_tenant_notice():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    tenant_id = str(data.get('tenant_id', '')).strip()
    notice_type = str(data.get('notice_type', 'expiration')).strip()
    custom_msg = str(data.get('custom_message', '')).strip()

    if not tenant_id:
        return jsonify({"error": "Missing tenant_id"}), 400

    bot_token = os.getenv("BOT_TOKEN")
    if not bot_token:
        return jsonify({"error": "BOT_TOKEN not configured"}), 500

    from database_manager import get_user_data
    ud = get_user_data(tenant_id)
    pro_expiry = ud.get('pro_expiry')
    
    expires_str = "Soon"
    time_str = "Action Required"
    if pro_expiry:
        try:
            exp_dt = datetime.datetime.fromisoformat(pro_expiry)
            expires_str = exp_dt.strftime("%B %d, %Y at %H:%M UTC")
            delta = exp_dt - datetime.datetime.now()
            days = int(delta.total_seconds() // 86400)
            hours = int((delta.total_seconds() % 86400) // 3600)
            if delta.total_seconds() <= 0:
                time_str = f"Expired {abs(days)} days ago"
            elif days == 0:
                time_str = f"{max(1, hours)} hours remaining"
            else:
                time_str = f"{days} days remaining"
        except:
            expires_str = str(pro_expiry)[:16]

    if notice_type == "expiration":
        text = (
            "⚠️ <b>WP Relay PRO — Expiration Notice</b>\n\n"
            "Dear Subscriber,\n"
            f"Your WP Relay PRO plan is scheduled to expire:\n"
            f"📅 <b>Expiration Date:</b> <code>{expires_str}</code>\n"
            f"⏳ <b>Time Remaining:</b> <b>{time_str}</b>\n\n"
            "<b>What happens upon expiration?</b>\n"
            "• Premium Anti-Ban Human Jitter Delay pauses\n"
            "• Dynamic Image Watermarking locks\n"
            "• High-Converting CTA Inline Buttons detach\n"
            "• Multi-Channel Drip Posting Pacer deactivates\n\n"
            "To maintain uninterrupted 24/7 routing, contact Administrator @apklord55 to renew your PRO tier."
        )
        button_text = "💎 RENEW PRO ACCESS ↗"
        button_url = "https://t.me/apklord55"

    elif notice_type == "warning":
        text = (
            "🚨 <b>CRITICAL WARNING: PRO Access Terminating Soon</b>\n\n"
            f"Your WP Relay PRO status for account <code>{tenant_id}</code> will terminate on <b>{expires_str}</b> ({time_str}).\n\n"
            "⚠️ <b>All active auto-swapping rules, forwarders, and spam protections will be frozen upon plan expiration.</b>\n\n"
            "Please contact Administrator @apklord55 immediately to avoid service interruption."
        )
        button_text = "⚡ CONTACT ADMIN @apklord55 ↗"
        button_url = "https://t.me/apklord55"

    elif notice_type == "custom":
        if not custom_msg:
            return jsonify({"error": "Custom message text cannot be empty"}), 400
        text = (
            "📢 <b>Official Notice from WP Relay Management</b>\n\n"
            f"{custom_msg}\n\n"
            "— <i>WP Relay Official Administration (@apklord55)</i>"
        )
        button_text = str(data.get('button_text', '')).strip() or "Open WP Relay Bot"
        button_url = str(data.get('button_url', '')).strip() or "https://t.me/wprelaybot"
    else:
        return jsonify({"error": f"Unknown notice_type: {notice_type}"}), 400

    payload = {
        "chat_id": tenant_id,
        "text": text,
        "parse_mode": "HTML",
        "reply_markup": {
            "inline_keyboard": [
                [{"text": button_text, "url": button_url}]
            ]
        }
    }

    try:
        r = requests.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json=payload,
            timeout=10
        )
        res_data = r.json()
        if res_data.get("ok"):
            return jsonify({
                "success": True,
                "message_id": res_data["result"]["message_id"],
                "tenant_id": tenant_id,
                "notice_type": notice_type
            })
        else:
            return jsonify({"success": False, "error": res_data.get("description", "Failed to send message")}), 400
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/admin_update_pro_subscription', methods=['POST'])
def api_admin_update_pro_subscription():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    tenant_id = str(data.get('tenant_id', '')).strip()
    action = str(data.get('action', '')).strip()
    try:
        days = int(data.get('days', 30))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid days value"}), 400
    notify = bool(data.get('notify_user', True))

    if not tenant_id or action not in ['add_days', 'set_days', 'set_lifetime', 'revoke']:
        return jsonify({"error": "Invalid action or tenant_id"}), 400
    if action in ['add_days', 'set_days'] and (days < 1 or days > 3650):
        return jsonify({"error": "Days must be between 1 and 3650"}), 400

    from database_manager import get_user_data, save_user_data
    ud = get_user_data(tenant_id)
    now = datetime.datetime.now()

    if not ud.get('pro_since') and action != 'revoke':
        ud['pro_since'] = now.isoformat()

    msg_to_send = None

    if action == 'set_days':
        ud['is_pro'] = True
        ud['pro_paused'] = False
        ud.pop('pro_expired_at', None)
        ud.pop('expiry_notified', None)
        ud.pop('expiry_warning_24h_notified', None)
        new_expiry = now + datetime.timedelta(days=days)
        ud['pro_expiry'] = new_expiry.isoformat()
        msg_to_send = (
            f"<b>WP Relay PRO Activated</b>\n\n"
            f"The Administrator has granted you <b>{days} day(s)</b> of PRO access.\n"
            f"<b>Expires On:</b> <code>{new_expiry.strftime('%B %d, %Y')}</code>\n\n"
            f"<b>All channel forwarders and automation features are active.</b>\n\n"
            f"Thank you for powering your channels with WP Relay."
        )

    elif action == 'add_days':
        ud['is_pro'] = True
        ud['pro_paused'] = False
        ud.pop('pro_expired_at', None)
        ud.pop('expiry_notified', None)
        ud.pop('expiry_warning_24h_notified', None)
        curr_expiry = ud.get('pro_expiry')
        base_time = now
        if curr_expiry:
            try:
                dt = datetime.datetime.fromisoformat(curr_expiry)
                if dt > now:
                    base_time = dt
            except:
                pass
        new_expiry = base_time + datetime.timedelta(days=days)
        ud['pro_expiry'] = new_expiry.isoformat()
        msg_to_send = (
            f"🎉 <b>WP Relay PRO Subscription Extended!</b>\n\n"
            f"The Administrator has added <b>+{days} days</b> of PRO access to your account.\n"
            f"📅 <b>New Expiry Date:</b> <code>{new_expiry.strftime('%B %d, %Y')}</code>\n\n"
            f"⚡ <b>All channel forwarders and automation features have been UNPAUSED and are active!</b>\n\n"
            f"Thank you for powering your channels with WP Relay!"
        )

    elif action == 'set_lifetime':
        ud['is_pro'] = True
        ud['pro_paused'] = False
        ud['pro_expiry'] = None
        ud.pop('pro_expired_at', None)
        ud.pop('expiry_notified', None)
        ud.pop('expiry_warning_24h_notified', None)
        msg_to_send = (
            "🌟 <b>Lifetime VIP PRO Granted!</b>\n\n"
            "Congratulations! The Administrator has upgraded your account to permanent Lifetime PRO with unrestricted access to all current and future features.\n\n"
            "⚡ <b>All channel forwarders and features are permanently UNPAUSED!</b>"
        )

    elif action == 'revoke':
        ud['is_pro'] = False
        ud['pro_paused'] = True
        ud['pro_expired_at'] = now.isoformat()
        ud['pro_expiry'] = None
        msg_to_send = (
            "⚠️ <b>WP Relay PRO Access Revoked</b>\n\n"
            "Your PRO tier has been revoked by the Administrator. All channel forwarders and features are now PAUSED. Contact @apklord55 for renewal inquiries."
        )

    save_user_data(tenant_id, ud)

    if notify and msg_to_send:
        bot_token = os.getenv("BOT_TOKEN")
        if bot_token:
            try:
                requests.post(
                    f"https://api.telegram.org/bot{bot_token}/sendMessage",
                    json={
                        "chat_id": tenant_id,
                        "text": msg_to_send,
                        "parse_mode": "HTML",
                        "reply_markup": {
                            "inline_keyboard": [
                                [{"text": "🚀 Open WP Relay Bot", "url": "https://t.me/wprelaybot"}]
                            ]
                        }
                    },
                    timeout=6
                )
            except:
                pass

    return jsonify({
        "success": True,
        "tenant_id": tenant_id,
        "is_pro": ud.get('is_pro'),
        "pro_expiry": ud.get('pro_expiry'),
        "pro_since": ud.get('pro_since')
    })

@app.route('/api/admin_toggle_feature', methods=['POST'])
def api_admin_toggle_feature():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    feature = data.get('feature')
    val = bool(data.get('value', False))
    if not feature:
        return jsonify({"error": "Missing feature name"}), 400

    from database_manager import get_feature_toggles, save_feature_toggles
    toggles = get_feature_toggles() or {}
    toggles[feature] = val
    save_feature_toggles(toggles)
    return jsonify({"success": True, "toggles": toggles})

def _post_telegram_broadcast_target(bot_token, target_id, msg_text, reply_markup=None, image_bytes=None, image_filename="promo.png", image_mime="image/png", image_url=""):
    """Deliver a broadcast message (text or photo+caption+inline button) to one Telegram chat."""
    import io

    def _call_with_retry(send_fn):
        r = send_fn()
        if r.status_code == 429:
            try:
                retry_after = int((r.json().get("parameters") or {}).get("retry_after", 3) or 3)
            except Exception:
                retry_after = 3
            time.sleep(min(retry_after + 1, 20))
            r = send_fn()
        return r

    has_file = bool(image_bytes)
    has_url = bool(image_url and image_url.startswith(("http://", "https://")))

    if not has_file and not has_url:
        payload = {"chat_id": target_id, "text": msg_text, "parse_mode": "HTML"}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return _call_with_retry(
            lambda: requests.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json=payload, timeout=10)
        )

    # Telegram sendPhoto enforces a 1024-character caption limit; split cleanly if longer
    if len(msg_text) <= 1024:
        if has_file:
            form_data = {"chat_id": target_id, "caption": msg_text, "parse_mode": "HTML"}
            if reply_markup:
                form_data["reply_markup"] = json.dumps(reply_markup)
            return _call_with_retry(
                lambda: requests.post(
                    f"https://api.telegram.org/bot{bot_token}/sendPhoto",
                    data=form_data,
                    files={"photo": (image_filename, io.BytesIO(image_bytes), image_mime)},
                    timeout=18,
                )
            )
        payload = {"chat_id": target_id, "photo": image_url, "caption": msg_text, "parse_mode": "HTML"}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return _call_with_retry(
            lambda: requests.post(f"https://api.telegram.org/bot{bot_token}/sendPhoto", json=payload, timeout=12)
        )

    # >1024 chars: send photo first, then full HTML text with attached inline button
    if has_file:
        photo_resp = _call_with_retry(
            lambda: requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendPhoto",
                data={"chat_id": target_id},
                files={"photo": (image_filename, io.BytesIO(image_bytes), image_mime)},
                timeout=18,
            )
        )
    else:
        photo_resp = _call_with_retry(
            lambda: requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendPhoto",
                json={"chat_id": target_id, "photo": image_url},
                timeout=12,
            )
        )
    if photo_resp.status_code != 200:
        return photo_resp

    text_payload = {"chat_id": target_id, "text": msg_text, "parse_mode": "HTML"}
    if reply_markup:
        text_payload["reply_markup"] = reply_markup
    return _call_with_retry(
        lambda: requests.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json=text_payload, timeout=10)
    )


def _resolve_local_promo_image(image_url):
    """Map an app-local promo/banner path (e.g. /promo/multi_profile.png) to an existing file on disk."""
    raw = str(image_url or "").strip().split("?", 1)[0]
    if not raw or raw.startswith(("http://", "https://")):
        return None
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = {
        "/promo/multi_profile.png": os.path.join(base_dir, "static", "multi_profile_vip_banner.png"),
        "/static/multi_profile_vip_banner.png": os.path.join(base_dir, "static", "multi_profile_vip_banner.png"),
        "/api/channel_card_preview": os.path.join(base_dir, "visual_card.png"),
    }
    path = candidates.get(raw)
    if path and os.path.exists(path):
        return path
    return None


@app.route('/promo/multi_profile.png', methods=['GET'])
def api_promo_multi_profile_banner():
    banner_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'multi_profile_vip_banner.png')
    if os.path.exists(banner_path):
        from flask import send_file
        return send_file(banner_path, mimetype='image/png')
    return jsonify({"error": "Promo banner not found"}), 404


@app.route('/api/admin_broadcast', methods=['POST'])
def api_admin_broadcast():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id and session.get('role') != 'admin':
        return jsonify({"error": "Admin privileges required"}), 403

    image_bytes = None
    image_filename = "promo.png"
    image_mime = "image/png"
    if request.files or request.form:
        data = request.form.to_dict()
        uploaded = request.files.get('image')
        if uploaded and uploaded.filename:
            image_bytes = uploaded.read()
            image_filename = secure_filename(uploaded.filename) or "promo.png"
            image_mime = uploaded.mimetype or "image/png"
        recipients_raw = data.get('recipients', '')
        if isinstance(recipients_raw, str) and recipients_raw.strip().startswith('['):
            try:
                recipients = json.loads(recipients_raw)
            except Exception:
                recipients = recipients_raw
        else:
            recipients = recipients_raw
    else:
        data = request.get_json(silent=True) or {}
        recipients = data.get('recipients')

    msg_text = str(data.get('message', '')).strip()
    btn_text = str(data.get('button_text', '')).strip()
    btn_url = str(data.get('button_url', '')).strip()
    image_url = str(data.get('image_url', '')).strip()
    raw_preview = data.get('preview', False)
    is_preview_flag = raw_preview if isinstance(raw_preview, bool) else str(raw_preview).strip().lower() in ('true', '1', 'yes')
    preview_only = is_preview_flag or (isinstance(recipients, str) and recipients.strip().lower() == 'preview_admin')

    if not msg_text:
        return jsonify({"error": "Message cannot be empty"}), 400

    if not image_bytes and image_url:
        local_promo = _resolve_local_promo_image(image_url)
        if local_promo:
            try:
                with open(local_promo, "rb") as _pf:
                    image_bytes = _pf.read()
                image_filename = os.path.basename(local_promo)
                image_mime = "image/png"
            except Exception:
                pass

    bot_token = os.getenv('BOT_TOKEN')
    if not bot_token:
        return jsonify({"error": "BOT_TOKEN not configured"}), 500

    from database_manager import get_tenants
    from channel_engine import normalize_telegram_url
    all_tenants = get_tenants()

    target_tenants = []
    if preview_only:
        target_tenants = [admin_id]
    elif recipients:
        if isinstance(recipients, list):
            target_tenants = [str(r).strip() for r in recipients if str(r).strip()]
        elif isinstance(recipients, str):
            if recipients.strip().lower() == 'all':
                target_tenants = [str(t) for t in all_tenants]
            else:
                target_tenants = [r.strip() for r in recipients.split(',') if r.strip()]

    if not target_tenants:
        target_tenants = [str(t) for t in all_tenants]

    seen = set()
    unique_targets = []
    for t in target_tenants:
        if t not in seen:
            seen.add(t)
            unique_targets.append(t)

    reply_markup = None
    if btn_text and btn_url:
        norm_url = normalize_telegram_url(btn_url)
        if norm_url:
            reply_markup = {"inline_keyboard": [[{"text": btn_text, "url": norm_url}]]}

    sent = 0
    failed = 0
    details = []
    for t in unique_targets:
        try:
            r = _post_telegram_broadcast_target(
                bot_token=bot_token,
                target_id=t,
                msg_text=msg_text,
                reply_markup=reply_markup,
                image_bytes=image_bytes,
                image_filename=image_filename,
                image_mime=image_mime,
                image_url=image_url,
            )
            if r.status_code == 200:
                sent += 1
                details.append({"chat_id": t, "status": "sent"})
            else:
                failed += 1
                details.append({"chat_id": t, "status": "failed", "error": r.text})
            time.sleep(0.05)
        except Exception as e:
            failed += 1
            details.append({"chat_id": t, "status": "failed", "error": str(e)})

    return jsonify({
        "success": True,
        "sent": sent,
        "failed": failed,
        "total": len(unique_targets),
        "details": details
    })

@app.route('/api/admin_whats_new', methods=['POST'])
def api_admin_whats_new():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id and session.get('role') != 'admin':
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    from database_manager import get_whats_new, save_whats_new, get_tenants, FEATURE_CATALOG
    import html as html_lib

    action = str(data.get('action', '') or '').strip().lower()
    existing = get_whats_new()

    if action == 'disable':
        if existing:
            existing['active'] = False
            saved = save_whats_new(existing)
        else:
            saved = save_whats_new({"active": False})
        return jsonify({"success": True, "whats_new": saved})

    active = bool(data.get('active', True))
    feature_key = str(data.get('feature_key', 'links') or 'links').strip().lower()
    valid_meta = next((f for f in FEATURE_CATALOG if f['key'] == feature_key), FEATURE_CATALOG[0])

    title = str(data.get('title', '') or '').strip() or valid_meta['default_title']
    message = str(data.get('message', '') or '').strip() or valid_meta['default_msg']
    badge = str(data.get('badge', "WHAT'S NEW") or "WHAT'S NEW").strip()
    button_text = str(data.get('button_text', '') or '').strip() or valid_meta['default_btn']
    image_url = str(data.get('image_url', '') or '').strip()

    new_id = existing.get('id') if (not active and existing.get('id')) else f"wn_{int(time.time() * 1000)}"
    saved = save_whats_new({
        "id": new_id,
        "active": active,
        "badge": badge,
        "title": title,
        "message": message,
        "feature_key": valid_meta['key'],
        "button_text": button_text,
        "image_url": image_url,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })

    result = {"success": True, "whats_new": saved}

    broadcast_bot = bool(data.get('broadcast_bot', False))
    broadcast_bot_preview = bool(data.get('broadcast_bot_preview', False))
    broadcast_channel = bool(data.get('broadcast_channel', False))
    channel_target = str(data.get('channel_target', '@webtgfv1') or '@webtgfv1').strip() or '@webtgfv1'
    channel_pin = bool(data.get('channel_pin', False))

    if broadcast_bot or broadcast_channel:
        safe_badge = html_lib.escape(saved['badge'])
        safe_title = html_lib.escape(saved['title'])
        safe_msg = html_lib.escape(saved['message'])
        safe_cmd = html_lib.escape(valid_meta.get('bot_cmd', '/links'))
        announcement_html = (
            f"✨ <b>{safe_badge}: {safe_title}</b>\n\n"
            f"{safe_msg}\n\n"
            f"👉 Tap below to jump straight to <b>{html_lib.escape(valid_meta['label'])}</b> (or send <code>{safe_cmd}</code>)."
        )
        bot_token = os.getenv('BOT_TOKEN', '').strip()

        if broadcast_bot:
            if not bot_token:
                result["bot_broadcast"] = {"success": False, "error": "BOT_TOKEN not configured"}
            else:
                targets = [admin_id] if broadcast_bot_preview else [str(t) for t in get_tenants()]
                if not targets:
                    targets = [admin_id]
                seen = set()
                unique_targets = [t for t in targets if not (t in seen or seen.add(t))]
                bot_reply_markup = {
                    "inline_keyboard": [[
                        {"text": f"🚀 {saved['button_text']}", "callback_data": f"goto_feat:{saved['feature_key']}"}
                    ]]
                }
                local_img_path = _resolve_local_promo_image(saved['image_url'])
                local_img_bytes = None
                if local_img_path:
                    try:
                        with open(local_img_path, "rb") as _lf:
                            local_img_bytes = _lf.read()
                    except Exception:
                        local_img_bytes = None
                sent_cnt = 0
                fail_cnt = 0
                for t in unique_targets:
                    try:
                        resp = _post_telegram_broadcast_target(
                            bot_token=bot_token,
                            target_id=t,
                            msg_text=announcement_html,
                            reply_markup=bot_reply_markup,
                            image_bytes=local_img_bytes,
                            image_filename=os.path.basename(local_img_path) if local_img_path else "promo.png",
                            image_url=saved['image_url'] if saved['image_url'].startswith(('http://', 'https://')) else "",
                        )
                        if resp.status_code == 200:
                            sent_cnt += 1
                        else:
                            fail_cnt += 1
                    except Exception:
                        fail_cnt += 1
                result["bot_broadcast"] = {"success": True, "sent": sent_cnt, "failed": fail_cnt, "total": len(unique_targets)}

        if broadcast_channel:
            try:
                import channel_engine
                bot_info = channel_engine.get_bot_status() if bot_token else {}
                bot_uname = str(bot_info.get('username') or channel_engine.DEFAULT_BOT_USERNAME).lstrip('@')
                deep_link = f"https://t.me/{bot_uname}?start=feat_{saved['feature_key']}"
                ch_img_path = _resolve_local_promo_image(saved['image_url'])
                ch_res = channel_engine.publish_to_channel(
                    text=announcement_html,
                    buttons=[{"text": f"🚀 {saved['button_text']}", "url": deep_link, "style": "primary"}],
                    pin=channel_pin,
                    target_channel=channel_target,
                    image_path=ch_img_path,
                )
                result["channel_broadcast"] = ch_res
            except Exception as ch_err:
                result["channel_broadcast"] = {"success": False, "error": str(ch_err)}

    return jsonify(result)

@app.route('/api/admin_ai_generate_broadcast', methods=['POST'])
def api_admin_ai_generate_broadcast():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id and session.get('role') != 'admin':
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    user_prompt = str(data.get('prompt', '')).strip()
    intent = str(data.get('intent', '')).strip().lower()
    bot_name = str(data.get('bot_name', '')).strip()
    bot_handle = str(data.get('bot_handle', '')).strip()

    try:
        from channel_engine import generate_broadcast_message
        res = generate_broadcast_message(
            intent=intent,
            user_prompt=user_prompt,
            bot_name=bot_name,
            bot_handle=bot_handle,
            strip_emojis=True
        )
        return jsonify({
            "success": True,
            "generated_message": res["generated_message"],
            "suggested_button_text": res.get("suggested_button_text") or str(data.get('button_text', '')).strip(),
            "suggested_button_url": res.get("suggested_button_url") or str(data.get('button_url', '')).strip(),
            "target_recipients": ["7531221514", "7600806544", "8094046191"] if (intent == 'reconnect' or (not intent and 'reconnect' in user_prompt.lower())) else []
        })
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        return jsonify({"error": f"AI generator error: {e}"}), 500

@app.route('/api/admin_update_api_config', methods=['POST'])
def api_admin_update_api_config():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    api_id = str(data.get('api_id', '')).strip()
    api_hash = str(data.get('api_hash', '')).strip()
    session_string = str(data.get('session_string', '')).strip()
    bot_token = str(data.get('bot_token', '')).strip()

    if api_id:
        os.environ['API_ID'] = api_id
        set_key(ENV_FILE, 'API_ID', api_id)
    if api_hash:
        os.environ['API_HASH'] = api_hash
        set_key(ENV_FILE, 'API_HASH', api_hash)
    if session_string:
        os.environ['SESSION_STRING'] = session_string
        set_key(ENV_FILE, 'SESSION_STRING', session_string)
    if bot_token:
        os.environ['BOT_TOKEN'] = bot_token
        set_key(ENV_FILE, 'BOT_TOKEN', bot_token)

    return jsonify({"success": True})

@app.route('/api/admin_test_bot_token', methods=['POST'])
def api_admin_test_bot_token():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    candidate_token = str(data.get('bot_token', '')).strip() or os.getenv('BOT_TOKEN', '').strip()
    if not candidate_token:
        return jsonify({"success": False, "error": "No bot token provided"}), 400

    try:
        import requests
        r = requests.get(f"https://api.telegram.org/bot{candidate_token}/getMe", timeout=8)
        d = r.json()
        if d.get("ok"):
            res = d.get("result", {})
            return jsonify({
                "success": True,
                "valid": True,
                "bot_id": res.get("id"),
                "username": res.get("username"),
                "first_name": res.get("first_name")
            })
        else:
            return jsonify({
                "success": False,
                "valid": False,
                "error": d.get("description", "Unauthorized")
            })
    except Exception as e:
        return jsonify({"success": False, "valid": False, "error": str(e)})

@app.route('/api/admin_channel_info', methods=['GET'])
def api_admin_channel_info():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    import channel_engine
    from database_manager import get_feature_toggles
    bot_st = channel_engine.get_bot_status()
    auto_cfg = channel_engine.get_autopilot_config()
    toggles = get_feature_toggles() or {}
    return jsonify({
        "success": True,
        "bot_status": bot_st,
        "autopilot": auto_cfg,
        "reminders_enabled": bool(toggles.get("official_channel_reminders_enabled", True)),
        "categories": channel_engine.TOPIC_CATEGORIES,
        "default_channel": channel_engine.DEFAULT_CHANNEL,
        "channel_url": channel_engine.OFFICIAL_CHANNEL_URL,
        "bot_username": channel_engine.DEFAULT_BOT_USERNAME,
        "has_card": os.path.exists("visual_card.png")
    })

@app.route('/api/admin_channel_generate', methods=['POST'])
def api_admin_channel_generate():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    category = str(data.get('category', '')).strip() or None
    prompt = str(data.get('custom_prompt', '')).strip() or None

    try:
        import channel_engine
        res = channel_engine.generate_channel_post(category_id=category, custom_prompt=prompt)
        return jsonify({
            "success": True,
            "text": res["text"],
            "buttons": res["buttons"],
            "model_used": res["model_used"],
            "card_title": res.get("card_title"),
            "card_subtitle": res.get("card_subtitle"),
            "category_badge": res.get("category_badge"),
            "theme": res.get("theme"),
            "feature_pills": res.get("feature_pills"),
            "format_used": res.get("format_used"),
            "has_image": bool(res.get("image_path") and os.path.exists(res.get("image_path"))),
            "image_url": f"/api/channel_card_preview?t={int(time.time())}"
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/channel_card_preview', methods=['GET'])
def api_channel_card_preview():
    card_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'visual_card.png')
    if os.path.exists(card_path):
        from flask import send_file
        return send_file(card_path, mimetype='image/png')
    return jsonify({"error": "Card not generated yet"}), 404

@app.route('/api/admin_channel_post', methods=['POST'])
def api_admin_channel_post():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    msg_text = str(data.get('message', '')).strip()
    if not msg_text:
        return jsonify({"error": "Message text cannot be empty"}), 400

    target_channel = str(data.get('channel', '@webtgfv1')).strip() or '@webtgfv1'
    buttons = data.get('buttons', [])
    pin = bool(data.get('pin', False))
    silent = bool(data.get('disable_notification', False))
    attach_card = bool(data.get('attach_card', True))
    promo_banner = str(data.get('promo_banner', '') or '').strip()
    card_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "visual_card.png")
    custom_banner_file = _resolve_local_promo_image(promo_banner) if promo_banner else None
    if attach_card:
        image_path = custom_banner_file if custom_banner_file else (card_file if os.path.exists(card_file) else None)
    else:
        image_path = None

    try:
        import channel_engine
        res = channel_engine.publish_to_channel(
            text=msg_text,
            buttons=buttons,
            pin=pin,
            target_channel=target_channel,
            disable_notification=silent,
            image_path=image_path
        )
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/admin_channel_autopilot', methods=['POST'])
def api_admin_channel_autopilot():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    try:
        data = request.get_json(silent=True) or {}
        import channel_engine
        cfg = channel_engine.get_autopilot_config()

        if 'enabled' in data:
            cfg['enabled'] = bool(data['enabled'])
        if 'frequency_hours' in data:
            try:
                cfg['frequency_hours'] = max(1, int(data['frequency_hours']))
            except Exception:
                pass

        channel_engine.save_autopilot_config(cfg)
        return jsonify({"success": True, "autopilot": cfg})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/admin_channel_autopilot_trigger', methods=['POST'])
def api_admin_channel_autopilot_trigger():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    import channel_engine, time
    try:
        data = request.get_json(silent=True) or {}
        req_category = data.get("category_id")
        post_data = channel_engine.generate_channel_post(category_id=req_category)
        should_pin = bool(post_data.get("should_pin", False))
        result = channel_engine.publish_to_channel(
            text=post_data["text"],
            buttons=post_data["buttons"],
            pin=should_pin,
            target_channel=channel_engine.DEFAULT_CHANNEL,
            image_path=post_data.get("image_path")
        )
        cfg = channel_engine.get_autopilot_config()
        cfg["last_posted_at"] = int(time.time())
        channel_engine.save_autopilot_config(cfg)
        return jsonify({
            "success": True,
            "result": result,
            "category": post_data.get("category_badge", "Intelligence"),
            "card_title": post_data.get("card_title", "WP RELAY TIP"),
            "theme": post_data.get("theme", "cyber_cyan"),
            "format": post_data.get("format_used")
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/admin_channel_delete_post', methods=['POST'])
def api_admin_channel_delete_post():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json(silent=True) or {}
    message_id = data.get('message_id')
    channel = data.get('channel', '@webtgfv1')
    if not message_id:
        return jsonify({"error": "Missing message_id"}), 400

    try:
        import channel_engine
        res = channel_engine.delete_channel_message(message_id, target_channel=channel)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/api/verify_official_channel', methods=['POST'])
def api_verify_official_channel():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id') or request.args.get('user_id')
    user_id, err = check_permission(requested_user, allow_paused=True)
    if err:
        return err

    import time
    import channel_engine
    from database_manager import get_user_data, save_user_data

    res = channel_engine.check_user_channel_membership(user_id)
    if res.get("fatal_channel_error") or (not res.get("checked") and res.get("error")):
        print(f"[VERIFY OFFICIAL CHANNEL] user={user_id} status={res.get('status')} error={res.get('error')}", flush=True)
    ud = get_user_data(user_id, force_refresh=True) or {}
    if res.get("joined") is True:
        ud["official_channel_joined"] = True
        ud["official_channel_checked_at"] = int(time.time())
        save_user_data(user_id, ud)
    elif res.get("joined") is False:
        ud["official_channel_joined"] = False
        ud["official_channel_checked_at"] = int(time.time())
        save_user_data(user_id, ud)

    return jsonify({
        "success": True,
        "joined": res.get("joined"),
        "checked": res.get("checked", False),
        "status": res.get("status"),
        "official_channel_handle": channel_engine.DEFAULT_CHANNEL,
        "official_channel_url": channel_engine.OFFICIAL_CHANNEL_URL,
        "error": res.get("error")
    })


@app.route('/api/admin_trigger_channel_reminders', methods=['POST'])
def api_admin_trigger_channel_reminders():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id and session.get('role') != 'admin':
        return jsonify({"error": "Admin privileges required"}), 403

    try:
        import channel_engine
        summary = channel_engine.run_official_channel_reminder_sweep()
        return jsonify({"success": True, "summary": summary})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/admin_logs', methods=['GET'])
def api_admin_logs():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user != admin_id:
        return jsonify({"error": "Admin privileges required"}), 403

    logs = []
    log_file = 'forwarder.log'
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()
                logs = [l.strip() for l in lines[-60:] if l.strip()]
        except Exception as e:
            logs = [f"Error reading log file: {e}"]
    else:
        logs = ["Log file does not exist yet."]

    return jsonify({"success": True, "logs": logs})

def check_feature_access(user_id, feature_key=None, requires_pro=True):
    ADMIN_ID = str(os.getenv("ADMIN_ID", "5628105961"))
    if str(user_id) == ADMIN_ID:
        return None
    from database_manager import get_user_data, get_feature_toggles
    user_data = get_user_data(user_id)
    is_pro = user_data.get('is_pro', False)
    toggles = get_feature_toggles() or {}

    is_paused = user_data.get('pro_paused') or (user_data.get('pro_expired_at') and not is_pro)
    if is_paused:
        return jsonify({
            "error": "Your PRO subscription has expired. All channel relays and features are paused. Contact @apklord55 to unpause.",
            "pro_paused": True,
            "pro_expired": True
        }), 403

    # 1. Check Admin Lock Toggle
    _DEFAULT_OPEN_FEATURES = {
        'cta_buttons_unlocked',
        'video_swap_unlocked',
        'image_swap_unlocked',
        'signal_images_unlocked',
        'payment_strip_unlocked',
        'link_rules_unlocked',
        'word_swap_unlocked',
        'smart_delay_unlocked',
        'voice_filter_unlocked',
        'profiles_unlocked',
        'official_channel_reminders_enabled',
    }
    if feature_key:
        if feature_key in _DEFAULT_OPEN_FEATURES:
            is_unlocked = toggles.get(feature_key, True)
        else:
            is_unlocked = toggles.get(feature_key, False)
        if not is_unlocked:
            return jsonify({"error": "This feature is currently locked by the Admin."}), 403

    # 2. Check PRO requirement
    if requires_pro and not is_pro:
        return jsonify({"error": "This is a PRO feature. Contact administrator @apklord55 to upgrade."}), 403

    return None

# --- SYNCHRONIZED NATIVE BOT BACKEND API ROUTES ---

def _resolve_request_profile_id(user_id, root_data, raw_profile_id, allow_non_vip_fallback=False, toggles=None):
    from database_manager import normalize_profile_id, is_vip_user, has_profile_2, is_profiles_feature_unlocked
    pid = normalize_profile_id(raw_profile_id)
    if pid == "1":
        return "1", None
    if not is_profiles_feature_unlocked(user_id, toggles=toggles):
        if allow_non_vip_fallback:
            return "1", None
        return None, (jsonify({
            "error": "This feature is currently locked by the Admin.",
            "admin_locked": True,
        }), 403)
    if not is_vip_user(user_id, root_data):
        if allow_non_vip_fallback:
            return "1", None
        return None, (jsonify({
            "error": "Profiles is a VIP (Lifetime PRO) feature. Message @apklord55 to upgrade to VIP.",
            "vip_required": True,
        }), 403)
    if not has_profile_2(root_data):
        if allow_non_vip_fallback:
            return "1", None
        return None, (jsonify({"error": "Profile 2 has not been created yet."}), 404)
    return "2", None


@app.route('/api/profiles', methods=['GET'])
def api_profiles():
    requested_user = request.args.get('user_id')
    user_id, err = check_permission(requested_user, allow_paused=True)
    if err:
        return err
    from database_manager import get_user_data, get_feature_toggles, build_profiles_summary
    root_data = get_user_data(user_id)
    toggles = get_feature_toggles() or {}
    summary = build_profiles_summary(user_id, root_data, toggles=toggles)
    return jsonify({"success": True, **summary})


@app.route('/api/manage_profile', methods=['POST'])
def api_manage_profile():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'profiles_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    action = str(data.get('action') or '').strip().lower()
    from database_manager import (
        get_user_data,
        build_profiles_summary,
        create_profile_2,
        rename_profile,
        set_profile_paused,
        delete_profile_2,
        is_vip_user,
    )
    root_data = get_user_data(user_id, force_refresh=True)

    if action == 'create':
        if not is_vip_user(user_id, root_data):
            return jsonify({
                "error": "Multi-Profile is a VIP (Lifetime PRO) feature. Message @apklord55 to upgrade to VIP.",
                "vip_required": True,
            }), 403
        raw_name = data.get('name', 'Profile 2')
        updated_root, c_err = create_profile_2(user_id, raw_name=raw_name)
        if c_err:
            return jsonify({"error": c_err}), 400
        return jsonify({
            "success": True,
            "created_profile_id": "2",
            **build_profiles_summary(user_id, updated_root),
        })

    if action == 'rename':
        if not is_vip_user(user_id, root_data):
            return jsonify({
                "error": "Multi-Profile is a VIP (Lifetime PRO) feature. Message @apklord55 to upgrade to VIP.",
                "vip_required": True,
            }), 403
        pid = data.get('profile_id', '1')
        raw_name = data.get('name', '')
        updated_root, clean_name, r_status = rename_profile(user_id, pid, raw_name)
        if updated_root is None:
            return jsonify({"error": r_status or "Invalid profile name."}), 400
        return jsonify({
            "success": True,
            "renamed_name": clean_name,
            "emoji_removed": (r_status == "stripped"),
            **build_profiles_summary(user_id, updated_root),
        })

    if action in ('pause', 'resume'):
        if not is_vip_user(user_id, root_data):
            return jsonify({
                "error": "Multi-Profile is a VIP (Lifetime PRO) feature. Message @apklord55 to upgrade to VIP.",
                "vip_required": True,
            }), 403
        pid = data.get('profile_id', '2')
        updated_root, p_err = set_profile_paused(user_id, pid, paused=(action == 'pause'))
        if p_err:
            return jsonify({"error": p_err}), 400
        return jsonify({
            "success": True,
            **build_profiles_summary(user_id, updated_root),
        })

    if action == 'delete':
        pid = str(data.get('profile_id', '2')).strip()
        if pid != '2':
            return jsonify({"error": "Profile 1 cannot be deleted."}), 400
        updated_root, d_err = delete_profile_2(user_id)
        if d_err:
            return jsonify({"error": d_err}), 400
        return jsonify({
            "success": True,
            **build_profiles_summary(user_id, updated_root),
        })

    return jsonify({"error": "Invalid profile action."}), 400


@app.route('/api/user_status', methods=['GET'])
def api_user_status():
    requested_user = request.args.get('user_id')
    user_id, err = check_permission(requested_user, allow_paused=True)
    if err:
        return err
        
    try:
        user_id = int(user_id)
    except:
        return jsonify({"error": "Invalid user_id"}), 400
        
    ADMIN_ID = os.getenv("ADMIN_ID", "")
    is_admin = (str(user_id) == str(ADMIN_ID))
    from database_manager import (
        get_user_data, get_feature_toggles, get_whats_new, FEATURE_CATALOG,
        get_profile_view, get_profile_name, build_profiles_summary,
    )
    import channel_engine
    root_data = get_user_data(user_id)
    toggles = get_feature_toggles() or {}
    active_pid, _ = _resolve_request_profile_id(user_id, root_data, request.args.get('profile_id'), allow_non_vip_fallback=True, toggles=toggles)
    user_data = get_profile_view(root_data, active_pid)
    profiles_summary = build_profiles_summary(user_id, root_data, toggles=toggles)
    whats_new = get_whats_new() or {}
    
    has_session = bool(root_data.get('session_string'))
    is_pro = root_data.get('is_pro', False)
    if is_admin:
        is_pro = True
        
    is_paused = bool(root_data.get('pro_paused') or (root_data.get('pro_expired_at') and not is_pro))
    if is_admin:
        is_paused = False

    submitted = root_data.get("feedback_submitted_count", 0)
    should_popup = (submitted < 3)
        
    return jsonify({
        "is_admin": is_admin,
        "should_popup_feedback": should_popup,
        "is_pro": is_pro,
        "is_vip": profiles_summary["is_vip"],
        "pro_expiry": root_data.get('pro_expiry'),
        "pro_expired_at": root_data.get('pro_expired_at'),
        "pro_paused": is_paused,
        "has_session": has_session,
        "official_channel_joined": bool(root_data.get('official_channel_joined', False)),
        "official_channel_handle": channel_engine.DEFAULT_CHANNEL,
        "official_channel_url": channel_engine.OFFICIAL_CHANNEL_URL,
        "feature_toggles": toggles,
        "active_profile_id": active_pid,
        "active_profile_name": get_profile_name(root_data, active_pid),
        "profiles_summary": profiles_summary,
        "sources_count": len(user_data.get('sources', [])),
        "targets_count": len(user_data.get('targets', [])),
        "sources": user_data.get('sources', []),
        "targets": user_data.get('targets', []),
        "text_swaps": user_data.get('text_swaps', {}),
        "replace_all_links_with": user_data.get('replace_all_links_with', ''),
        "exclude_link_keywords": user_data.get('exclude_link_keywords', ''),
        "link_rules": user_data.get('link_rules', []),
        "replace_all_usernames_with": user_data.get('replace_all_usernames_with', ''),
        "image_override_enabled": user_data.get('image_override_enabled', True),
        "image_swap_url": user_data.get('image_swap_url', ''),
        "signal_image_enabled": bool(user_data.get('signal_image_enabled', False)),
        "signal_image_mode": user_data.get('signal_image_mode', 'random'),
        "signal_image_keywords": user_data.get('signal_image_keywords', ''),
        "signal_images": format_signal_images_for_api(user_id, user_data.get('signal_images', [])),
        "video_override_enabled": user_data.get('video_override_enabled', True),
        "video_swap_url": user_data.get('video_swap_url', ''),
        "ai_watermark_mode": user_data.get('ai_watermark_mode', 'off'),
        "ai_watermark_target": user_data.get('ai_watermark_target', ''),
        "ai_watermark_replace": user_data.get('ai_watermark_replace', ''),
        "cta_buttons": user_data.get('cta_buttons', []),
        "smart_delay_enabled": user_data.get('smart_delay_enabled', False),
        "drip_interval": user_data.get('drip_interval', 0),
        "sleep_mode": user_data.get('sleep_mode', {"enabled": False, "start_time": "22:00", "end_time": "08:00", "timezone_offset": 0}),
        "mirror_delete": user_data.get('mirror_delete', False),
        "auto_delete_limit": user_data.get('auto_delete_limit', 0),
        "strip_payment_details": user_data.get('strip_payment_details', False),
        "payment_details_mode": user_data.get('payment_details_mode', 'strip'),
        "payment_replacement_text": user_data.get('payment_replacement_text', ''),
        "disable_voicenotes": user_data.get('disable_voicenotes', False),
        "whats_new": whats_new,
        "feature_catalog": FEATURE_CATALOG,
    })

def validate_channel_input(x):
    import re
    x = x.strip()
    if not x: return None, "Empty input"
    if x.startswith('-100') and x[4:].isdigit(): return x, None
    if x.lstrip('-').isdigit(): return x, None
    if x.startswith('@') and len(x) > 3: return x, None
    if 't.me/c/' in x:
        m = re.search(r't\.me/c/(\d+)', x)
        if m: return f"-100{m.group(1)}", None
    if 't.me/' in x:
        m = re.search(r't\.me/([^/\?]+)', x)
        if m:
            u = m.group(1)
            if u in ['joinchat'] or u.startswith('+'):
                return None, "Private invite links (joinchat/+) are not supported. Use a public @username or numeric -100 ID."
            return f"@{u}", None
    return None, "Invalid format. Enter a valid @username or -100 ID."

@app.route('/api/manage_channel', methods=['POST'])
def api_manage_channel():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    channel_type = data.get('type')
    action = data.get('action')
    channel_id = data.get('channel_id')
    if not all([channel_type, action, channel_id]):
        return jsonify({"error": "Missing params"}), 400
    if action == 'add':
        parsed_id, err = validate_channel_input(channel_id)
        if err: return jsonify({"error": err}), 400
        channel_id = parsed_id
    from database_manager import get_user_data, get_profile_view, update_profile_fields, find_source_conflict_profile
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    user_data = get_profile_view(root_data, pid)
    if channel_type not in ['sources', 'targets']:
        return jsonify({"error": "Invalid type"}), 400
    current_list = list(user_data.get(channel_type, []) or [])
    if action == 'add':
        if channel_type == 'sources':
            conflict_pid, conflict_name = find_source_conflict_profile(root_data, channel_id, target_profile_id=pid)
            if conflict_pid:
                return jsonify({
                    "error": f"This source channel is already assigned to profile \"{conflict_name}\". A source channel can only belong to one profile."
                }), 409
        if channel_id not in current_list:
            current_list.append(channel_id)
    elif action == 'remove':
        if channel_id in current_list:
            current_list.remove(channel_id)
    update_profile_fields(user_id, pid, {channel_type: current_list})
    return jsonify({"success": True, "list": current_list, "profile_id": pid})

@app.route('/api/manage_swap', methods=['POST'])
def api_manage_swap():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'word_swap_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    action = data.get('action')
    old_word = data.get('old_word')
    new_word = data.get('new_word')
    if not all([action, old_word]):
        return jsonify({"error": "Missing params"}), 400
    from database_manager import get_user_data, get_profile_view, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    user_data = get_profile_view(root_data, pid)
    text_swaps = dict(user_data.get('text_swaps', {}) or {})
    if action == 'add':
        if not new_word:
            return jsonify({"error": "Missing replacement word"}), 400
        text_swaps[old_word] = new_word
    elif action == 'remove':
        if old_word in text_swaps:
            del text_swaps[old_word]
    update_profile_fields(user_id, pid, {'text_swaps': text_swaps})
    return jsonify({"success": True, "swaps": text_swaps, "profile_id": pid})

@app.route('/api/toggle_setting', methods=['POST'])
def api_toggle_setting():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    key = data.get('key')
    val = data.get('val')
    if not key:
        return jsonify({"error": "Missing key"}), 400

    if key == 'mirror_delete' and val:
        lock_err = check_feature_access(user_id, 'deletion_unlocked', requires_pro=True)
        if lock_err:
            return lock_err
    elif key == 'smart_delay_enabled':
        lock_err = check_feature_access(user_id, 'smart_delay_unlocked', requires_pro=False)
        if lock_err:
            return lock_err
    elif key == 'strip_payment_details':
        lock_err = check_feature_access(user_id, 'payment_strip_unlocked', requires_pro=False)
        if lock_err:
            return lock_err
    elif key == 'disable_voicenotes':
        lock_err = check_feature_access(user_id, 'voice_filter_unlocked', requires_pro=False)
        if lock_err:
            return lock_err

    from database_manager import get_user_data, save_user_data, update_profile_fields, PROFILE_SCOPED_DEFAULTS
    root_data = get_user_data(user_id)
    if key in PROFILE_SCOPED_DEFAULTS:
        pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
        if p_err:
            return p_err
        update_profile_fields(user_id, pid, {key: bool(val)})
        return jsonify({"success": True, "val": bool(val), "profile_id": pid})
    root_data[key] = bool(val)
    save_user_data(user_id, root_data)
    return jsonify({"success": True, "val": bool(val)})


@app.route('/api/save_payment_settings', methods=['POST'])
def api_save_payment_settings():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'payment_strip_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    mode = str(data.get('mode') or data.get('action') or 'strip').strip().lower()
    if mode not in ('off', 'strip', 'replace'):
        return jsonify({"error": "Invalid mode"}), 400
    replacement_text = str(data.get('replacement_text') or '').strip()[:1200]
    if mode == 'replace' and not replacement_text:
        return jsonify({"error": "Enter your replacement account or wallet details first."}), 400

    from database_manager import get_user_data, get_profile_view, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    patch = {}
    if 'replacement_text' in data:
        patch['payment_replacement_text'] = replacement_text
    if mode == 'off':
        patch['strip_payment_details'] = False
    elif mode == 'replace':
        patch['strip_payment_details'] = True
        patch['payment_details_mode'] = 'replace'
    else:
        patch['strip_payment_details'] = True
        patch['payment_details_mode'] = 'strip'

    updated_root = update_profile_fields(user_id, pid, patch)
    user_data = get_profile_view(updated_root, pid)
    return jsonify({
        "success": True,
        "profile_id": pid,
        "strip_payment_details": bool(user_data.get('strip_payment_details', False)),
        "payment_details_mode": user_data.get('payment_details_mode', 'strip'),
        "payment_replacement_text": user_data.get('payment_replacement_text', ''),
    })

@app.route('/api/save_branding', methods=['POST'])
def api_save_branding():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'link_rules_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    from database_manager import get_user_data, get_profile_view, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    patch = {
        'replace_all_links_with': str(data.get('global_link', '') or '').strip(),
        'exclude_link_keywords': str(data.get('exclude_keywords', '') or '').strip(),
        'replace_all_usernames_with': str(data.get('global_username', '') or '').strip(),
    }
    if 'link_rules' in data and isinstance(data['link_rules'], list):
        sanitized_rules = []
        for r in data['link_rules']:
            if isinstance(r, dict):
                m_val = str(r.get('match', '') or '').strip()
                rep_val = str(r.get('replace', '') or '').strip()
                if m_val:
                    sanitized_rules.append({"match": m_val, "replace": rep_val})
        patch['link_rules'] = sanitized_rules
    updated_root = update_profile_fields(user_id, pid, patch)
    user_data = get_profile_view(updated_root, pid)
    return jsonify({"success": True, "profile_id": pid, "link_rules": user_data.get('link_rules', [])})

@app.route('/api/manage_link_rule', methods=['POST'])
def api_manage_link_rule():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'link_rules_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    action = str(data.get('action', '') or '').strip().lower()
    if action not in ('add', 'remove'):
        return jsonify({"error": "Invalid action"}), 400

    from database_manager import get_user_data, get_profile_view, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    user_data = get_profile_view(root_data, pid)
    rules = list(user_data.get('link_rules', []) or [])

    if action == 'add':
        match_kw = str(data.get('match', '') or '').strip()
        replace_url = str(data.get('replace', '') or '').strip()
        if not match_kw:
            return jsonify({"error": "Please enter a link keyword or domain to match"}), 400
        if len(rules) >= 25:
            return jsonify({"error": "Maximum 25 specific link rules allowed"}), 400
        updated = False
        for item in rules:
            if isinstance(item, dict) and str(item.get('match', '')).strip().lower() == match_kw.lower():
                item['match'] = match_kw
                item['replace'] = replace_url
                updated = True
                break
        if not updated:
            rules.append({"match": match_kw, "replace": replace_url})
    elif action == 'remove':
        idx = data.get('index')
        match_kw = str(data.get('match', '') or '').strip().lower()
        if idx is not None and isinstance(idx, int) and 0 <= idx < len(rules):
            rules.pop(idx)
        elif match_kw:
            rules = [r for r in rules if not (isinstance(r, dict) and str(r.get('match', '')).strip().lower() == match_kw)]

    update_profile_fields(user_id, pid, {'link_rules': rules})
    return jsonify({"success": True, "profile_id": pid, "link_rules": rules})

@app.route('/api/manage_cta', methods=['POST'])
def api_manage_cta():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'cta_buttons_unlocked', requires_pro=True)
    if lock_err:
        return lock_err

    action = data.get('action')
    if not action:
        return jsonify({"error": "Missing action"}), 400
    from database_manager import get_user_data, get_profile_view, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    user_data = get_profile_view(root_data, pid)
    btns = list(user_data.get('cta_buttons', []) or [])
    if action == 'add':
        btn_text = data.get('text', '').strip()
        btn_url = data.get('url', '').strip()
        if not btn_text or not btn_url:
            return jsonify({"error": "Missing text or url"}), 400
        if not btn_url.startswith(('http://', 'https://', 't.me/')):
            btn_url = 'https://' + btn_url
        btns.append({"text": btn_text, "url": btn_url})
    elif action == 'remove':
        idx = data.get('index')
        if idx is not None and 0 <= idx < len(btns):
            btns.pop(idx)
    elif action == 'clear':
        btns = []
    update_profile_fields(user_id, pid, {'cta_buttons': btns})
    return jsonify({"success": True, "profile_id": pid, "cta_buttons": btns})

@app.route('/api/save_media_url', methods=['POST'])
def api_save_media_url():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    m_type = data.get('type')
    url = data.get('url', '').strip()
    if not m_type:
        return jsonify({"error": "Missing type"}), 400

    if m_type == 'image':
        lock_err = check_feature_access(user_id, 'image_swap_unlocked', requires_pro=False)
        if lock_err:
            return lock_err
    elif m_type == 'video':
        lock_err = check_feature_access(user_id, 'video_swap_unlocked', requires_pro=True)
        if lock_err:
            return lock_err

    from database_manager import get_user_data, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    patch = {}
    if m_type == 'image':
        patch = {'image_swap_url': url, 'image_swap_path': ''}
    elif m_type == 'video':
        patch = {'video_swap_url': url, 'video_swap_path': ''}
    if patch:
        update_profile_fields(user_id, pid, patch)
    return jsonify({"success": True, "profile_id": pid})


@app.route('/api/signal_image/<target_user_id>/<img_id>', methods=['GET'])
def api_serve_signal_image(target_user_id, img_id):
    sig = request.args.get('sig', '')
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    authorized = verify_signal_image_sig(target_user_id, img_id, sig) or (
        auth_user and (auth_user == str(target_user_id) or auth_user == admin_id)
    )
    if not authorized:
        return jsonify({"error": "Unauthorized"}), 401

    from database_manager import get_user_data, get_profile_view, read_signal_image_bytes, has_profile_2
    root_data = get_user_data(target_user_id) or {}
    ext = "jpg"
    search_pools = [get_profile_view(root_data, "1").get('signal_images') or []]
    if has_profile_2(root_data):
        search_pools.append(get_profile_view(root_data, "2").get('signal_images') or [])
    for pool in search_pools:
        for item in pool:
            if str(item.get('id') or '') == str(img_id):
                ext = item.get('ext') or "jpg"
                break
    raw_bytes, mime = read_signal_image_bytes(target_user_id, img_id, ext)
    if not raw_bytes:
        return jsonify({"error": "Image not found"}), 404
    return Response(raw_bytes, mimetype=mime or "image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.route('/api/upload_signal_images', methods=['POST'])
def api_upload_signal_images():
    requested_user = request.form.get('user_id') or request.args.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'signal_images_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    from database_manager import MAX_SIGNAL_IMAGES, get_user_data, get_profile_view, append_signal_image_records
    root_data = get_user_data(user_id, force_refresh=True) or {}
    raw_pid = request.form.get('profile_id') or request.args.get('profile_id')
    pid, p_err = _resolve_request_profile_id(user_id, root_data, raw_pid)
    if p_err:
        return p_err
    cur_data = get_profile_view(root_data, pid)
    files = request.files.getlist('images') or request.files.getlist('images[]')
    remaining = max(0, MAX_SIGNAL_IMAGES - len(cur_data.get('signal_images') or []))
    prefix = "p2_" if pid == "2" else "sig_"

    new_records, file_errors = _process_signal_file_uploads(user_id, files, remaining_slots=remaining, id_prefix=prefix)
    raw_urls = request.form.get('urls', '').strip()
    if raw_urls and (remaining - len(new_records)) > 0:
        new_records.extend(_build_signal_url_records(raw_urls, remaining_slots=(remaining - len(new_records)), id_prefix=prefix))

    if not new_records:
        msg = file_errors[0] if file_errors else "Select one or more valid image files (JPG, PNG, WEBP)."
        return jsonify({"error": msg, "errors": file_errors}), 400

    updated, added, overflow = append_signal_image_records(user_id, new_records, auto_enable=True, profile_id=pid)
    return jsonify({
        "success": True,
        "profile_id": pid,
        "added": added,
        "overflow": overflow,
        "errors": file_errors,
        "signal_image_enabled": bool(updated.get('signal_image_enabled', True)),
        "signal_images": format_signal_images_for_api(user_id, updated.get('signal_images', [])),
    })


@app.route('/api/manage_signal_images', methods=['POST'])
def api_manage_signal_images():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    lock_err = check_feature_access(user_id, 'signal_images_unlocked', requires_pro=False)
    if lock_err:
        return lock_err

    action = str(data.get('action') or 'save_settings').strip().lower()
    from database_manager import (
        MAX_SIGNAL_IMAGES,
        get_user_data,
        get_profile_view,
        update_profile_fields,
        delete_signal_image_blob,
        append_signal_image_records,
    )
    root_data = get_user_data(user_id, force_refresh=True) or {}
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    prefix = "p2_" if pid == "2" else "sig_"

    if action == 'add_urls':
        cur = get_profile_view(root_data, pid)
        remaining = max(0, MAX_SIGNAL_IMAGES - len(cur.get('signal_images') or []))
        recs = _build_signal_url_records(data.get('urls', ''), remaining_slots=remaining, id_prefix=prefix)
        if not recs:
            return jsonify({"error": "Enter at least one valid http:// or https:// image link."}), 400
        updated, added, overflow = append_signal_image_records(user_id, recs, auto_enable=True, profile_id=pid)
        return jsonify({
            "success": True,
            "profile_id": pid,
            "added": added,
            "overflow": overflow,
            "signal_image_enabled": bool(updated.get('signal_image_enabled', True)),
            "signal_images": format_signal_images_for_api(user_id, updated.get('signal_images', [])),
        })

    user_data = get_profile_view(root_data, pid)
    patch = {}
    if action == 'delete':
        img_id = str(data.get('image_id') or '').strip()
        kept = []
        for item in (user_data.get('signal_images') or []):
            if str(item.get('id') or '') == img_id:
                delete_signal_image_blob(user_id, item)
            else:
                kept.append(item)
        patch['signal_images'] = kept
    elif action == 'clear':
        for item in (user_data.get('signal_images') or []):
            delete_signal_image_blob(user_id, item)
        patch['signal_images'] = []
        patch['signal_image_enabled'] = False
    elif action == 'save_settings':
        if 'enabled' in data:
            patch['signal_image_enabled'] = bool(data.get('enabled'))
        mode = str(data.get('mode') or user_data.get('signal_image_mode', 'random')).strip().lower()
        patch['signal_image_mode'] = mode if mode in ('random', 'sequence') else 'random'
        if 'keywords' in data:
            patch['signal_image_keywords'] = str(data.get('keywords') or '').strip()[:400]
    else:
        return jsonify({"error": "Unknown action"}), 400

    updated_root = update_profile_fields(user_id, pid, patch)
    updated_view = get_profile_view(updated_root, pid)
    return jsonify({
        "success": True,
        "profile_id": pid,
        "signal_image_enabled": bool(updated_view.get('signal_image_enabled', False)),
        "signal_image_mode": updated_view.get('signal_image_mode', 'random'),
        "signal_image_keywords": updated_view.get('signal_image_keywords', ''),
        "signal_images": format_signal_images_for_api(user_id, updated_view.get('signal_images', [])),
    })


@app.route('/api/save_watermark', methods=['POST'])
def api_save_watermark():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    if data.get('mode') and data.get('mode') != 'off':
        lock_err = check_feature_access(user_id, 'ai_watermark_unlocked', requires_pro=True)
        if lock_err:
            return lock_err

    from database_manager import get_user_data, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    update_profile_fields(user_id, pid, {
        'ai_watermark_mode': data.get('mode', 'off'),
        'ai_watermark_target': data.get('target', '').strip(),
        'ai_watermark_replace': data.get('replace', '').strip(),
    })
    return jsonify({"success": True, "profile_id": pid})

@app.route('/api/set_drip', methods=['POST'])
def api_set_drip():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    interval = data.get('interval', 0)
    if int(interval) > 0:
        lock_err = check_feature_access(user_id, 'drip_posting_unlocked', requires_pro=True)
        if lock_err:
            return lock_err

    from database_manager import get_user_data, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    patch = {'drip_interval': int(interval)}
    if int(interval) == 0:
        patch['drip_queue'] = []
    update_profile_fields(user_id, pid, patch)
    return jsonify({"success": True, "profile_id": pid, "interval": int(interval)})

@app.route('/api/save_sleep_mode', methods=['POST'])
def api_save_sleep_mode():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    if data.get('enabled'):
        lock_err = check_feature_access(user_id, 'sleep_mode_unlocked', requires_pro=True)
        if lock_err:
            return lock_err

    from database_manager import get_user_data, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    update_profile_fields(user_id, pid, {
        'sleep_mode': {
            "enabled": bool(data.get('enabled', False)),
            "start_time": data.get('start_time', '22:00'),
            "end_time": data.get('end_time', '08:00'),
            "timezone_offset": float(data.get('timezone_offset', 0))
        }
    })
    return jsonify({"success": True, "profile_id": pid})

@app.route('/api/save_auto_delete', methods=['POST'])
def api_save_auto_delete():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    user_id, err = check_permission(requested_user)
    if err:
        return err

    limit = data.get('limit', 0)
    if int(limit) > 0:
        lock_err = check_feature_access(user_id, 'deletion_unlocked', requires_pro=True)
        if lock_err:
            return lock_err

    from database_manager import get_user_data, update_profile_fields
    root_data = get_user_data(user_id)
    pid, p_err = _resolve_request_profile_id(user_id, root_data, data.get('profile_id'))
    if p_err:
        return p_err
    update_profile_fields(user_id, pid, {'auto_delete_limit': int(limit)})
    return jsonify({"success": True, "profile_id": pid, "limit": int(limit)})

@app.route('/miniapp')
def miniapp():
    # Only resolve server user ID if caller is already authenticated
    auth_user = get_authenticated_user() or ""
    html = get_miniapp_html()
    html = html.replace('let SERVER_USER_ID = "";', f'let SERVER_USER_ID = "{auth_user}";')
    return html

@app.route('/api/feedback', methods=['POST'])
def submit_feedback():
    data = request.get_json(silent=True) or {}
    requested_user = data.get('user_id')
    chat_id, err = check_permission(requested_user)
    if err:
        return err

    text = data.get('text', '')
    if text and chat_id:
        from database_manager import get_user_data, save_user_data
        ud = get_user_data(chat_id)
        submitted = ud.get('feedback_submitted_count', 0)
        ud['feedback_submitted_count'] = submitted + 1
        save_user_data(chat_id, ud)
        import requests, os
        admin_id = os.getenv('ADMIN_ID')
        bot_token = os.getenv('BOT_TOKEN')
        if admin_id and bot_token:
            url = f'https://api.telegram.org/bot{bot_token}/sendMessage'
            payload = {'chat_id': admin_id, 'text': f'Feature Request!\n\nFrom: {chat_id}\n\nMessage:\n{text}'}
            try: requests.post(url, json=payload, timeout=15)
            except: pass
    return jsonify({'success': True})

def start_autopilot_worker():
    # If running under Werkzeug reloader, only run in the main child process
    if os.environ.get("WERKZEUG_RUN_MAIN") == "false":
        return

    def loop():
        import time
        import gc
        time.sleep(120)  # initial delay to let server & telethon settle
        while True:
            try:
                import channel_engine
                channel_engine.run_autopilot_tick()
                gc.collect()
                try:
                    import ctypes
                    ctypes.CDLL("libc.so.6").malloc_trim(0)
                except Exception:
                    pass
            except Exception as e:
                print(f"[AUTOPILOT WORKER ERROR] {e}", flush=True)
            time.sleep(900) # check every 15 minutes to prevent memory cascades

    import threading
    t = threading.Thread(target=loop, daemon=True)
    t.start()

if os.getenv("WPRELAY_SKIP_WORKERS") != "1":
    start_autopilot_worker()


def start_official_channel_reminder_worker():
    if os.environ.get("WERKZEUG_RUN_MAIN") == "false":
        return

    def loop():
        import time
        import gc
        time.sleep(180)
        while True:
            try:
                import channel_engine
                summary = channel_engine.run_official_channel_reminder_sweep()
                if not summary.get("skipped"):
                    print(
                        f"[CHANNEL REMINDER SWEEP] checked={summary.get('checked')} "
                        f"joined={summary.get('already_joined')} reminded={summary.get('reminded')} "
                        f"cooldown={summary.get('skipped_cooldown')} blocked={summary.get('blocked')}",
                        flush=True,
                    )
                gc.collect()
            except Exception as e:
                print(f"[CHANNEL REMINDER WORKER ERROR] {e}", flush=True)
            time.sleep(3600)

    import threading
    t = threading.Thread(target=loop, daemon=True, name="OfficialChannelReminderThread")
    t.start()


if os.getenv("WPRELAY_SKIP_WORKERS") != "1":
    start_official_channel_reminder_worker()

def start_memory_cleanup_worker():
    def loop():
        import time
        import gc
        while True:
            time.sleep(60)
            gc.collect()
            try:
                import ctypes
                libc = ctypes.CDLL("libc.so.6")
                libc.malloc_trim(0)
            except Exception:
                pass
    import threading
    t = threading.Thread(target=loop, daemon=True)
    t.start()

if os.getenv("WPRELAY_SKIP_WORKERS") != "1":
    start_memory_cleanup_worker()

@app.route('/api/engine_status', methods=['GET'])
def api_engine_status():
    import time
    fwd_status = "offline"
    fwd_age = None
    try:
        if os.path.exists('status.json'):
            with open('status.json', 'r') as f:
                st = json.load(f)
                fwd_age = time.time() - st.get('last_seen', 0)
                if fwd_age < 35:
                    fwd_status = "online"
    except Exception as e:
        fwd_status = f"error: {e}"

    bot_status = "offline"
    bot_age = None
    try:
        if os.path.exists('bot_status.json'):
            with open('bot_status.json', 'r') as f:
                st = json.load(f)
                bot_age = time.time() - st.get('last_seen', 0)
                if bot_age < 45:
                    bot_status = st.get('status', 'online')
    except Exception as e:
        bot_status = f"error: {e}"

    return jsonify({
        "success": True,
        "version": "unified-v3",
        "forwarder_status": fwd_status,
        "forwarder_heartbeat_age_sec": round(fwd_age, 1) if fwd_age is not None else None,
        "bot_status": bot_status,
        "bot_heartbeat_age_sec": round(bot_age, 1) if bot_age is not None else None
    })

def start_unified_background_engine():
    import threading
    import asyncio
    import sys
    import time

    def run_forwarder():
        while True:
            try:
                from forwarder import monitor_users
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(monitor_users())
            except (asyncio.CancelledError, Exception) as e:
                print(f"[FORWARDER ENGINE RESTART] Forwarder loop exited ({e}). Restarting in 5s...", flush=True)
                time.sleep(5)
            except BaseException as be:
                print(f"[FORWARDER CRITICAL] {be}. Restarting in 5s...", flush=True)
                time.sleep(5)

    def run_control_bot():
        while True:
            try:
                from control_bot import main as control_bot_main
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(control_bot_main())
            except Exception as e:
                print(f"[CONTROL BOT RESTART] Bot loop exited ({e}). Restarting in 5s...", flush=True)
                time.sleep(5)
            except BaseException as be:
                print(f"[CONTROL BOT CRITICAL] {be}. Restarting in 5s...", flush=True)
                time.sleep(5)

    fwd_thread = threading.Thread(target=run_forwarder, daemon=True, name="UnifiedForwarderThread")
    bot_thread = threading.Thread(target=run_control_bot, daemon=True, name="UnifiedBotThread")

    fwd_thread.start()
    bot_thread.start()
    print("[UNIFIED ENGINE] Background Telegram Forwarder and Control Bot threads started successfully.", flush=True)

if os.getenv("WPRELAY_SKIP_WORKERS") != "1":
    start_unified_background_engine()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)


