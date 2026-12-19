from io import BytesIO

from reportlab.pdfgen.canvas import Canvas


def test_only_current_user_can_set_their_display_name(client, owner, other):
    path = "/api/v1/auth/me"
    assert client.patch(path, json={"display_name": "Someone"}).status_code == 401
    for invalid in ({"email": "a@example.com"}, {"display_name": "   "},
                    {"display_name": "Jane", "is_active": False}, {"display_name": "x" * 101}):
        assert client.patch(path, headers=owner[1], json=invalid).status_code == 422
    response = client.patch(path, headers=owner[1], json={"display_name": "  小林  "})
    assert response.status_code == 200 and response.json()["display_name"] == "小林"
    assert client.get(path, headers=owner[1]).json()["display_name"] == "小林"
    assert client.get(path, headers=other[1]).json()["display_name"] is None


def test_workspace_counts_recent_items_and_isolation(client, owner, other):
    endpoint = "/api/v1/overview"
    assert client.get(endpoint).status_code == 401
    headers = owner[1]
    path = "/api/v1/knowledge-bases"
    empty = client.get(endpoint, headers=headers).json()
    assert empty == dict(notes=0, bookmarks=0, daily_questions=[0] * 7, base_count=0, document_count=0, conversation_count=0,
                         recent_documents=[], recent_conversations=[])
    paths = [
        path + "/" + client.post(path, headers=headers, json={"name": title}).json()["id"]
        for title in ("Library", "Notes")
    ]
    buffer = BytesIO()
    pdf = Canvas(buffer)
    pdf.drawString(20, 750, "Workspace test")
    pdf.save()
    upload = client.post(paths[0] + "/documents", headers=headers,
                         files={"file": ("notes.pdf", buffer.getvalue(), "application/pdf")})
    assert upload.status_code == 201
    for i in range(6):
        response = client.post(paths[i % 2] + "/conversations", headers=headers, json={"title": str(i)})
        assert response.status_code == 201
    data = client.get(endpoint, headers=headers).json()
    assert (data["base_count"], data["document_count"], data["conversation_count"]) == (2, 1, 6)
    assert [row["title"] for row in data["recent_conversations"]] == ["5", "4", "3", "2", "1"]
    assert data["recent_documents"] == [upload.json()]
    assert client.get(endpoint, headers=other[1]).json() == empty
