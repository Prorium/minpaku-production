#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
import sqlite3
from datetime import datetime
from flask import Flask, request, jsonify
from flask_cors import CORS
import requests

app = Flask(__name__)

# CORS設定
FRONTEND_ORIGIN = os.environ.get('FRONTEND_ORIGIN', 'https://prorium.github.io')
CORS(app, origins=[FRONTEND_ORIGIN])

# LINE設定
LINE_CHANNEL_SECRET = os.environ.get('LINE_CHANNEL_SECRET', '')
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get('LINE_CHANNEL_ACCESS_TOKEN', '')

# データベース初期化
def init_db():
    conn = sqlite3.connect('minpaku.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS simulations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            region TEXT NOT NULL,
            operation TEXT NOT NULL,
            area_m2 INTEGER NOT NULL,
            capacity INTEGER NOT NULL,
            law_type TEXT NOT NULL,
            monthly_revenue INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

# 地域名変換
def convert_region(region):
    region_map = {
        'tokyo': '東京都',
        'osaka': '大阪府',
        'kyoto': '京都府',
        'fukuoka': '福岡県'
    }
    return region_map.get(region.lower(), region)

# 運用方式変換
def convert_operation(operation):
    operation_map = {
        'purchase': '購入',
        'rental': '転貸（サブリース）'
    }
    return operation_map.get(operation.lower(), operation)

# 収支計算
def calculate_revenue(region, operation, area_m2, capacity):
    base_rates = {
        '東京都': 8000,
        '大阪府': 6000,
        '京都府': 5500,
        '福岡県': 4500
    }
    
    base_rate = base_rates.get(region, 5000)
    area_factor = min(area_m2 / 25.0, 2.0)
    capacity_factor = capacity * 0.8
    operation_factor = 0.9 if operation == '購入' else 0.7
    
    monthly_revenue = int(base_rate * area_factor * capacity_factor * operation_factor * 30)
    return monthly_revenue

# 1. POST /api/simulation/save
@app.route('/api/simulation/save', methods=['POST', 'OPTIONS'])
def save_simulation():
    if request.method == 'OPTIONS':
        return '', 200
    
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'JSON data required'}), 400
        
        # 必須項目チェック
        required_fields = ['user_id', 'region', 'operation', 'area_m2', 'capacity', 'law_type']
        for field in required_fields:
            if field not in data or data[field] is None or data[field] == '':
                return jsonify({'error': f'{field} is required'}), 400
        
        # 面積チェック（N/A禁止）
        try:
            area_m2 = int(data['area_m2'])
            if area_m2 <= 0:
                return jsonify({'error': 'area_m2 must be positive integer'}), 400
        except (ValueError, TypeError):
            return jsonify({'error': 'area_m2 must be valid integer'}), 400
        
        # 収容人数チェック
        try:
            capacity = int(data['capacity'])
            if capacity <= 0:
                return jsonify({'error': 'capacity must be positive integer'}), 400
        except (ValueError, TypeError):
            return jsonify({'error': 'capacity must be valid integer'}), 400
        
        # 地域・運用方式変換
        region = convert_region(data['region'])
        operation = convert_operation(data['operation'])
        
        # 収支計算
        monthly_revenue = calculate_revenue(region, operation, area_m2, capacity)
        
        # データベース保存
        conn = sqlite3.connect('minpaku.db')
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO simulations (user_id, region, operation, area_m2, capacity, law_type, monthly_revenue)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            data['user_id'],
            region,
            operation,
            area_m2,
            capacity,
            data['law_type'],
            monthly_revenue
        ))
        conn.commit()
        conn.close()
        
        return jsonify({
            'message': 'シミュレーション結果を保存しました',
            'status': 'success'
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# 2. GET /api/simulation/latest
@app.route('/api/simulation/latest', methods=['GET'])
def get_latest_simulation():
    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({'error': 'user_id parameter required'}), 400
    
    try:
        conn = sqlite3.connect('minpaku.db')
        cursor = conn.cursor()
        cursor.execute('''
            SELECT region, operation, area_m2, capacity, law_type, monthly_revenue, created_at
            FROM simulations 
            WHERE user_id = ? 
            ORDER BY created_at DESC 
            LIMIT 1
        ''', (user_id,))
        
        result = cursor.fetchone()
        conn.close()
        
        if not result:
            return jsonify({'error': 'No simulation found for this user'}), 404
        
        return jsonify({
            'region': result[0],
            'operation': result[1],
            'area_m2': result[2],
            'capacity': result[3],
            'law_type': result[4],
            'monthly_revenue': result[5],
            'created_at': result[6]
        }), 200
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# 3. POST /webhook (LINE専用)
@app.route('/webhook', methods=['POST'])
def webhook():
    try:
        body = request.get_data(as_text=True)
        events = json.loads(body).get('events', [])
        
        for event in events:
            if event['type'] == 'message' and event['message']['type'] == 'text':
                message_text = event['message']['text'].strip()
                
                if message_text == '結果':
                    user_id = event['source']['userId']
                    reply_token = event['replyToken']
                    
                    # 最新シミュレーション結果取得
                    conn = sqlite3.connect('minpaku.db')
                    cursor = conn.cursor()
                    cursor.execute('''
                        SELECT region, operation, area_m2, capacity, law_type, monthly_revenue
                        FROM simulations 
                        WHERE user_id = ? 
                        ORDER BY created_at DESC 
                        LIMIT 1
                    ''', (user_id,))
                    
                    result = cursor.fetchone()
                    conn.close()
                    
                    if result:
                        reply_message = f"""【民泊シミュレーター結果】
地域：{result[0]}
運用：{result[1]}
面積：{result[2]}㎡
収容人数：{result[3]}名
法令区分：{result[4]}
参考収支：¥{result[5]:,}/月（試算）"""
                    else:
                        reply_message = "シミュレーション結果が見つかりません。まずはシミュレーションを実行してください。"
                    
                    # LINE返信
                    headers = {
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {LINE_CHANNEL_ACCESS_TOKEN}'
                    }
                    
                    payload = {
                        'replyToken': reply_token,
                        'messages': [{
                            'type': 'text',
                            'text': reply_message
                        }]
                    }
                    
                    requests.post(
                        'https://api.line.me/v2/bot/message/reply',
                        headers=headers,
                        json=payload
                    )
        
        return '', 200
        
    except Exception as e:
        app.logger.error(f"Webhook error: {str(e)}")
        return '', 200  # 常に200を返す

# 4. GET /health (監視用)
@app.route('/health', methods=['GET'])
def health_check():
    return 'ok', 200

# 405エラー対策
@app.errorhandler(405)
def method_not_allowed(e):
    return jsonify({'error': 'Method not allowed'}), 405

# 404エラー対策
@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Endpoint not found'}), 404

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)

