from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
c = canvas.Canvas("samples/sample_d6.pdf", pagesize=letter)
c.setFont("Helvetica-Bold", 14); c.drawString(72, 720, "Random Encounter (d6)")
c.setFont("Helvetica", 11)
rows = [("1","Wandering merchant"),("2","Rattlesnake nest"),("3","Dust devil"),("4","Bandit scouts"),("5","Abandoned wagon"),("6","Spirit lights")]
c.drawString(72, 695, "d6"); c.drawString(130, 695, "Encounter")
y = 675
for r, t in rows:
    c.drawString(72, y, r); c.drawString(130, y, t); y -= 18
c.save()
